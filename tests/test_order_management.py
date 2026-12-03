from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from app.database.models import Order, OrderItem, OrderStatus, Payment, PaymentStatus
from app.database.repositories import orders as order_repository
from app.filters.admin import IsAdmin
from app.handlers import orders as order_handlers
from app.keyboards.admin import admin_home_keyboard


def make_order(
    *, order_id: int = 4, status: str = OrderStatus.NEW.value, created_at: datetime | None = None
) -> Order:
    return Order(
        id=order_id,
        user_id=10,
        status=status,
        customer_name='Анна "<тест>&',
        customer_phone="+7 900 000-00-00",
        delivery_address="Москва, <улица & дом>",
        comment='Оставить у двери "тихо" & быстро',
        total=Decimal("1500.00"),
        created_at=created_at or datetime(2026, 10, 15, 12, 30, tzinfo=UTC),
    )


def make_item(*, item_id: int = 1, name: str = 'Макарон <"Клубника"> & ваниль') -> OrderItem:
    return OrderItem(
        id=item_id,
        order_id=4,
        product_id=None,
        product_name=name,
        unit_price=Decimal("375.00"),
        quantity=4,
    )


class FakeScalars:
    def __init__(self, values):
        self.values = values

    def all(self):
        return self.values


class FakeSession:
    def __init__(self, *, order=None, items=None, payments=None):
        self.order = order
        self.items = items or []
        self.payments = payments or []
        self.statements = []
        self.flush = AsyncMock()
        self.scalar = AsyncMock(side_effect=lambda statement: self._scalar(statement))
        self.scalars = AsyncMock(side_effect=lambda statement: self._scalars(statement))

    def _scalar(self, statement):
        self.statements.append(statement)
        return self.order

    def _scalars(self, statement):
        self.statements.append(statement)
        entity = statement.column_descriptions[0].get("entity")
        return FakeScalars(self.payments if entity is Payment else self.items)


class FakeSessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class FakeSessionFactory:
    def __init__(self, session):
        self.session = session
        self.begin_calls = 0

    def __call__(self):
        return FakeSessionContext(self.session)

    def begin(self):
        self.begin_calls += 1
        return FakeSessionContext(self.session)


async def test_list_orders_orders_new_first_and_applies_limit_and_offset():
    newest = make_order(order_id=2, status=OrderStatus.NEW.value)
    recent = make_order(order_id=3, status=OrderStatus.CONFIRMED.value)
    session = FakeSession(items=[newest, recent])

    result = await order_repository.list_orders(session, limit=2, offset=8)

    assert result == [newest, recent]
    statement = session.statements[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "CASE WHEN (orders.status =" in sql
    assert "orders.created_at DESC" in sql
    assert "orders.id DESC" in sql
    assert statement._limit_clause.value == 2
    assert statement._offset_clause.value == 8


async def test_get_order_with_items_returns_order_and_saved_items():
    order = make_order()
    item = make_item()
    session = FakeSession(order=order, items=[item])

    result = await order_repository.get_order_with_items(session, order.id)

    assert result == (order, [item])
    assert session.scalar.await_count == 1
    assert session.scalars.await_count == 1


async def test_get_order_with_items_returns_none_for_missing_order():
    session = FakeSession(order=None)

    result = await order_repository.get_order_with_items(session, 404)

    assert result is None
    session.scalars.assert_not_awaited()


async def test_set_order_status_updates_valid_status():
    order = make_order()
    session = FakeSession(order=order)

    result = await order_repository.set_order_status(session, order.id, OrderStatus.CONFIRMED)

    assert result is order
    assert order.status == OrderStatus.CONFIRMED.value
    session.flush.assert_awaited_once()


async def test_set_order_status_rejects_invalid_status():
    session = FakeSession(order=make_order())

    with pytest.raises(ValueError, match="Unsupported order status"):
        await order_repository.set_order_status(session, 4, "processing")

    session.scalar.assert_not_awaited()


async def test_set_order_status_returns_none_when_missing():
    session = FakeSession(order=None)

    result = await order_repository.set_order_status(session, 404, OrderStatus.COMPLETED)

    assert result is None
    session.flush.assert_not_awaited()


async def test_completed_order_cannot_be_reopened():
    order = make_order(status=OrderStatus.COMPLETED.value)
    session = FakeSession(order=order)

    with pytest.raises(ValueError, match="cannot be reopened"):
        await order_repository.set_order_status(session, order.id, OrderStatus.IN_PROGRESS)

    assert order.status == OrderStatus.COMPLETED.value
    session.flush.assert_not_awaited()


async def test_cancelled_order_deactivates_pending_payments_and_preserves_paid_fact():
    order = make_order()
    pending = Payment(
        id=1,
        order_id=order.id,
        provider="tbank",
        provider_order_id="ma-4-active",
        provider_payment_id="1001",
        status=PaymentStatus.PENDING.value,
        amount=150000,
        currency="RUB",
        payment_url="https://securepay.example/active",
    )
    paid = Payment(
        id=2,
        order_id=order.id,
        provider="tbank",
        provider_order_id="ma-4-paid",
        provider_payment_id="1002",
        status=PaymentStatus.PAID.value,
        amount=150000,
        currency="RUB",
    )
    session = FakeSession(order=order, payments=[pending, paid])

    result = await order_repository.set_order_status(session, order.id, OrderStatus.CANCELLED)

    assert result is order
    assert order.status == OrderStatus.CANCELLED.value
    assert order.payment_status == PaymentStatus.PAID.value
    assert pending.status == PaymentStatus.CANCELED.value
    assert pending.payment_url is None
    assert paid.status == PaymentStatus.PAID.value
    session.flush.assert_awaited_once()


def test_admin_home_contains_catalog_and_orders_buttons():
    buttons = [button for row in admin_home_keyboard().inline_keyboard for button in row]

    assert [(button.text, button.callback_data) for button in buttons] == [
        ("🗂 Управлять каталогом", "admin:catalog"),
        ("📦 Заказы", "orders:list"),
    ]


async def test_admin_can_open_orders_list(monkeypatch):
    session_factory = FakeSessionFactory(FakeSession())
    monkeypatch.setattr(order_handlers, "session_factory", session_factory)
    page_orders = [make_order()]
    list_mock = AsyncMock(return_value=page_orders)
    monkeypatch.setattr(order_handlers, "list_orders", list_mock)
    monkeypatch.setattr(
        "app.filters.admin.get_settings",
        lambda: SimpleNamespace(admin_chat_id=123456789),
    )
    answer = AsyncMock()
    edit_text = AsyncMock()
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123456789),
        message=SimpleNamespace(edit_text=edit_text),
        answer=answer,
        data="orders:list",
    )

    assert await IsAdmin()(callback)
    await order_handlers.orders_list_start(callback)

    list_mock.assert_awaited_once()
    assert list_mock.await_args.kwargs == {"limit": order_handlers.ORDERS_PER_PAGE + 1, "offset": 0}
    assert "Заказы" in edit_text.await_args.args[0]
    assert "🆕" in edit_text.await_args.args[0]
    answer.assert_awaited_once()


async def test_non_admin_cannot_use_orders_callbacks(monkeypatch):
    monkeypatch.setattr(
        "app.filters.admin.get_settings",
        lambda: SimpleNamespace(admin_chat_id=123456789),
    )
    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(order_handlers, "list_orders", list_mock)
    event = SimpleNamespace(from_user=SimpleNamespace(id=555))

    assert not await IsAdmin()(event)
    assert all(
        any(isinstance(event_filter.callback, IsAdmin) for event_filter in handler.filters or [])
        for handler in order_handlers.router.callback_query.handlers
    )

    list_mock.assert_not_awaited()


async def test_orders_page_navigation_is_bounded_and_empty_page_has_back_links(monkeypatch):
    monkeypatch.setattr(order_handlers, "session_factory", FakeSessionFactory(FakeSession()))
    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(order_handlers, "list_orders", list_mock)
    edit_text = AsyncMock()
    callback = SimpleNamespace(
        data="orders:page:2",
        message=SimpleNamespace(edit_text=edit_text),
        answer=AsyncMock(),
    )

    await order_handlers.orders_page(callback)

    assert list_mock.await_args.kwargs == {"limit": order_handlers.ORDERS_PER_PAGE + 1, "offset": 16}
    assert "На этой странице заказов нет" in edit_text.await_args.args[0]
    callback_data = [
        button.callback_data
        for row in edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert "orders:page:1" in callback_data
    assert "admin:home" in callback_data


async def test_malformed_page_callback_does_not_query_orders(monkeypatch):
    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(order_handlers, "list_orders", list_mock)
    callback = SimpleNamespace(data="orders:page:2:3", answer=AsyncMock())

    await order_handlers.orders_page(callback)

    list_mock.assert_not_awaited()
    callback.answer.assert_awaited_once_with("Некорректный номер страницы.", show_alert=True)


def test_order_card_uses_saved_values_and_escapes_user_text():
    order = make_order()
    item = make_item()

    text = "\n".join(order_handlers._order_lines(order, [item]))

    assert "&lt;тест&gt;&amp;" in text
    assert "&quot;" in text
    assert "Москва, &lt;улица &amp; дом&gt;" in text
    assert "+7 900 000-00-00" in text
    assert "Комментарий: Оставить у двери &quot;тихо&quot; &amp; быстро" in text
    assert "Создан: 15.10.2026 12:30" in text
    assert "&lt;&quot;Клубника&quot;&gt;" in text
    assert "375 ₽ / шт. (1 500 ₽)" in text
    assert "Итого: 1 500 ₽" in text
    assert "Подтверждён" not in text
    assert "Новый" in text


def test_long_order_details_are_split_below_telegram_limit():
    order = make_order()
    order.delivery_address = "🌸<&>" * 1_000
    order.comment = "Подробная заметка " * 500

    chunks = order_handlers._order_card_chunks(order, [make_item()])

    assert len(chunks) > 1
    assert all(order_handlers._utf16_length(chunk) <= order_handlers._MESSAGE_LIMIT_UNITS for chunk in chunks)
    assert all("<&>" not in chunk for chunk in chunks)


async def test_card_shows_items_and_status_actions(monkeypatch):
    order = make_order()
    item = make_item(name="Архивный вкус")
    session_factory = FakeSessionFactory(FakeSession(order=order, items=[item]))
    monkeypatch.setattr(order_handlers, "session_factory", session_factory)
    answer = AsyncMock()
    edit_text = AsyncMock()
    callback = SimpleNamespace(
        data="orders:view:4:0",
        message=SimpleNamespace(edit_text=edit_text, answer=AsyncMock()),
        answer=answer,
    )

    await order_handlers.order_open(callback)

    assert "Архивный вкус" in edit_text.await_args.args[0]
    assert "Новый" in edit_text.await_args.args[0]
    assert any(
        button.callback_data == "orders:status:4:confirmed:0"
        for row in edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    )
    answer.assert_awaited_once()


async def test_completed_status_is_saved_and_terminal_card_has_no_status_actions(monkeypatch):
    order = make_order(status=OrderStatus.CONFIRMED.value)
    item = make_item()
    factory = FakeSessionFactory(FakeSession(order=order, items=[item]))
    monkeypatch.setattr(order_handlers, "session_factory", factory)
    callback = SimpleNamespace(
        data="orders:status:4:completed:0",
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )

    await order_handlers.order_status_change(callback)

    assert order.status == OrderStatus.COMPLETED.value
    buttons = [
        button
        for row in callback.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert [button.callback_data for button in buttons] == ["orders:page:0"]
    callback.answer.assert_awaited_once()


async def test_cancel_status_action_asks_for_confirmation_before_saving(monkeypatch):
    order = make_order()
    session = FakeSession(order=order, items=[make_item()])
    monkeypatch.setattr(order_handlers, "session_factory", FakeSessionFactory(session))
    callback = SimpleNamespace(
        data="orders:status:4:cancelled:0",
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )

    await order_handlers.order_status_change(callback)

    assert order.status == OrderStatus.NEW.value
    session.flush.assert_not_awaited()
    assert "Отменить заказ №4?" in callback.message.edit_text.await_args.args[0]
    assert callback.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard[0][
        0
    ].callback_data == ("orders:cancel-confirm:4:0")
    callback.answer.assert_awaited_once()


async def test_cancel_keeps_order_and_items(monkeypatch):
    order = make_order()
    item = make_item()
    session = FakeSession(order=order, items=[item])
    factory = FakeSessionFactory(session)
    monkeypatch.setattr(order_handlers, "session_factory", factory)
    monkeypatch.setattr(order_handlers, "cancel_active_order_payment", AsyncMock())
    callback = SimpleNamespace(
        data="orders:cancel-confirm:4:0",
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )

    await order_handlers.order_cancel_confirm(callback)

    assert factory.begin_calls == 1
    assert order.status == OrderStatus.CANCELLED.value
    assert session.flush.await_count == 1
    assert item.order_id == order.id
    assert item.product_name == 'Макарон <"Клубника"> & ваниль'
    assert "Отменён" in callback.message.edit_text.await_args.args[0]
