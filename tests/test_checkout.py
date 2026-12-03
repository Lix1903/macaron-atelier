from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database.repositories.orders import NewOrder, UnavailableCartProductsError
from app.handlers import checkout
from app.states.checkout import Checkout


class Transaction:
    def __init__(self, session: object) -> None:
        self.session = session

    async def __aenter__(self) -> object:
        return self.session

    async def __aexit__(self, *_: object) -> None:
        return None


class SessionFactory:
    def __init__(self) -> None:
        self.session = object()
        self.begin_calls = 0

    def begin(self) -> Transaction:
        self.begin_calls += 1
        return Transaction(self.session)


class CheckoutState:
    def __init__(self, data: dict[str, object] | None = None) -> None:
        self.data = data or {}
        self.current_state = Checkout.confirmation
        self.clear_calls = 0

    async def get_data(self) -> dict[str, object]:
        return self.data.copy()

    async def get_state(self) -> str | None:
        return getattr(self.current_state, "state", self.current_state)

    async def update_data(self, **kwargs: object) -> None:
        self.data.update(kwargs)

    async def set_state(self, state: object) -> None:
        self.current_state = state

    async def clear(self) -> None:
        self.clear_calls += 1
        self.data.clear()
        self.current_state = None


async def test_save_comment_generates_token_for_confirmation_button(monkeypatch) -> None:
    telegram_user = SimpleNamespace(id=42)
    database_user = SimpleNamespace(id=17)
    line = SimpleNamespace(
        product=SimpleNamespace(name="Фисташка"),
        quantity=2,
        subtotal=Decimal(800),
    )
    session_factory = SessionFactory()
    state = CheckoutState({"name": "Анна", "phone": "+7 900 000-00-00", "delivery": "Москва"})
    message = SimpleNamespace(text="нет", from_user=telegram_user, answer=AsyncMock())

    monkeypatch.setattr(checkout, "session_factory", session_factory)
    monkeypatch.setattr(checkout, "get_or_create_user", AsyncMock(return_value=database_user))
    monkeypatch.setattr(checkout, "get_cart_lines", AsyncMock(return_value=[line]))

    await checkout.save_comment(message, state)

    token = state.data["confirm_token"]
    confirm_button = message.answer.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
    assert isinstance(token, str) and token
    assert confirm_button.callback_data == f"order:confirm:{token}"
    assert state.current_state == Checkout.confirmation


async def test_repeated_confirmation_creates_only_one_order(monkeypatch) -> None:
    telegram_user = SimpleNamespace(id=42)
    database_user = SimpleNamespace(id=17)
    session_factory = SessionFactory()
    state = CheckoutState(
        {
            "name": "Анна",
            "phone": "+7 900 000-00-00",
            "delivery": "Москва",
            "comment": "нет",
            "confirm_token": "attempt-1",
        }
    )
    order = SimpleNamespace(id=3, total=Decimal(800))
    create_order = AsyncMock(return_value=(order, []))
    notify_admin = AsyncMock()
    callback = SimpleNamespace(
        data="order:confirm:attempt-1",
        from_user=telegram_user,
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    monkeypatch.setattr(checkout, "session_factory", session_factory)
    monkeypatch.setattr(checkout, "get_or_create_user", AsyncMock(return_value=database_user))
    monkeypatch.setattr(checkout, "create_order_from_cart", create_order)
    monkeypatch.setattr(checkout, "notify_admin", notify_admin)

    await checkout.confirm_order(callback, state, SimpleNamespace())
    await checkout.confirm_order(callback, state, SimpleNamespace())

    create_order.assert_awaited_once_with(
        session_factory.session,
        database_user,
        NewOrder(
            customer_name="Анна",
            customer_phone="+7 900 000-00-00",
            delivery_address="Москва",
            comment=None,
        ),
    )
    assert session_factory.begin_calls == 1
    assert state.clear_calls == 1
    notify_admin.assert_awaited_once()
    assert callback.message.edit_text.await_count == 1
    assert callback.answer.await_args_list[0].args == ("Заказ отправлен",)
    assert callback.answer.await_args_list[1].args == ("Подтверждение устарело. Начните оформление заново.",)
    assert callback.answer.await_args_list[1].kwargs == {"show_alert": True}


async def test_old_confirmation_token_cannot_confirm_new_checkout(monkeypatch) -> None:
    callback = SimpleNamespace(
        data="order:confirm:old-attempt",
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    state = CheckoutState({"confirm_token": "new-attempt"})
    session_factory = SessionFactory()
    create_order = AsyncMock()
    monkeypatch.setattr(checkout, "session_factory", session_factory)
    monkeypatch.setattr(checkout, "create_order_from_cart", create_order)

    await checkout.confirm_order(callback, state, SimpleNamespace())

    assert session_factory.begin_calls == 0
    create_order.assert_not_awaited()
    callback.message.edit_text.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        "Подтверждение устарело. Начните оформление заново.", show_alert=True
    )


async def test_legacy_confirmation_callback_is_rejected() -> None:
    callback = SimpleNamespace(answer=AsyncMock())

    await checkout.reject_legacy_confirmation(callback)

    callback.answer.assert_awaited_once_with(
        "Подтверждение устарело. Начните оформление заново.", show_alert=True
    )


async def test_hidden_cart_product_is_reported_without_clearing_or_notifying(monkeypatch) -> None:
    telegram_user = SimpleNamespace(id=42)
    session_factory = SessionFactory()
    state = CheckoutState(
        {
            "name": "Анна",
            "phone": "+7 900 000-00-00",
            "delivery": "Москва",
            "comment": "нет",
            "confirm_token": "attempt-1",
        }
    )
    create_order = AsyncMock(side_effect=UnavailableCartProductsError(["Роза"]))
    notify_admin = AsyncMock()
    callback = SimpleNamespace(
        data="order:confirm:attempt-1",
        from_user=telegram_user,
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )

    monkeypatch.setattr(checkout, "session_factory", session_factory)
    monkeypatch.setattr(checkout, "get_or_create_user", AsyncMock(return_value=SimpleNamespace(id=17)))
    monkeypatch.setattr(checkout, "create_order_from_cart", create_order)
    monkeypatch.setattr(checkout, "notify_admin", notify_admin)

    await checkout.confirm_order(callback, state, SimpleNamespace())

    create_order.assert_awaited_once()
    notify_admin.assert_not_awaited()
    assert state.clear_calls == 1
    assert state.current_state is None
    callback.message.edit_text.assert_not_awaited()
    callback.answer.assert_awaited_once_with("В корзине есть скрытые товары.", show_alert=True)
    callback.message.answer.assert_awaited_once()
    assert "Роза" in callback.message.answer.await_args.args[0]


async def test_cleared_checkout_rejects_stale_confirmation(monkeypatch) -> None:
    callback = SimpleNamespace(
        data="order:confirm:attempt-1",
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    state = CheckoutState()
    state.current_state = None
    session_factory = SessionFactory()
    create_order = AsyncMock()
    monkeypatch.setattr(checkout, "session_factory", session_factory)
    monkeypatch.setattr(checkout, "create_order_from_cart", create_order)

    await checkout.confirm_order(callback, state, SimpleNamespace())

    create_order.assert_not_awaited()
    assert session_factory.begin_calls == 0
    callback.message.edit_text.assert_not_awaited()
    callback.answer.assert_awaited_once_with(
        "Подтверждение устарело. Начните оформление заново.", show_alert=True
    )
