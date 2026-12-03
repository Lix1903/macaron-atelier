from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.handlers import cart
from app.keyboards.cart import cart_keyboard


class Transaction:
    def __init__(self, session: object) -> None:
        self.session = session
        self.exited = False

    async def __aenter__(self) -> object:
        return self.session

    async def __aexit__(self, *_: object) -> None:
        self.exited = True


class SessionFactory:
    def __init__(self) -> None:
        self.session = object()
        self.transaction = Transaction(self.session)
        self.begin_calls = 0

    def begin(self) -> Transaction:
        self.begin_calls += 1
        return self.transaction


@pytest.mark.parametrize("source", ["reply", "inline"], ids=["reply-button", "inline-button"])
async def test_open_cart_uses_internal_user_id(monkeypatch: pytest.MonkeyPatch, source: str) -> None:
    telegram_user = SimpleNamespace(id=4_000_000_001)
    database_user = SimpleNamespace(id=17)
    session_factory = SessionFactory()
    get_user = AsyncMock(return_value=database_user)
    get_lines = AsyncMock(return_value=[])
    keyboard = object()

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "get_cart_lines", get_lines)
    monkeypatch.setattr(cart, "cart_text", lambda _: "Корзина")
    monkeypatch.setattr(cart, "cart_keyboard", lambda _: keyboard)

    if source == "reply":
        message = SimpleNamespace(from_user=telegram_user, answer=AsyncMock())
        await cart.show_cart(message, SimpleNamespace(clear=AsyncMock()))
        message.answer.assert_awaited_once_with("Корзина", reply_markup=keyboard)
    else:
        message = SimpleNamespace(edit_text=AsyncMock())
        callback = SimpleNamespace(from_user=telegram_user, message=message, answer=AsyncMock())
        await cart.show_cart_callback(callback, SimpleNamespace(clear=AsyncMock()))
        message.edit_text.assert_awaited_once_with("Корзина", reply_markup=keyboard)
        callback.answer.assert_awaited_once_with()

    assert session_factory.begin_calls == 1
    assert session_factory.transaction.exited
    get_user.assert_awaited_once_with(session_factory.session, telegram_user)
    get_lines.assert_awaited_once_with(session_factory.session, database_user.id)


def make_callback(data: str) -> SimpleNamespace:
    return SimpleNamespace(
        data=data,
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )


def test_available_cart_keyboard_has_quantity_and_remove_buttons() -> None:
    line = SimpleNamespace(
        product=SimpleNamespace(id=23, name="Фисташка", is_available=True),
        quantity=2,
    )

    rows = cart_keyboard([line]).inline_keyboard

    assert [button.text for button in rows[0]] == ["➖", "Фисташка · 2 шт.", "➕"]
    assert rows[0][0].callback_data == "cart:minus:23"
    assert rows[0][2].callback_data == "cart:plus:23"
    assert rows[1][0].text == "🗑 Удалить"
    assert rows[1][0].callback_data == "cart:remove:23"


def test_unavailable_cart_keyboard_only_has_remove_action() -> None:
    line = SimpleNamespace(
        product=SimpleNamespace(id=23, name="Фисташка", is_available=False),
        quantity=2,
    )

    rows = cart_keyboard([line]).inline_keyboard
    product_row = rows[0]

    assert product_row[0].text == "🗑 Удалить"
    assert product_row[0].callback_data == "cart:remove:23"
    assert product_row[1].text == "⚠️ Фисташка · 2 шт."
    assert all(button.callback_data != "cart:plus:23" for row in rows for button in row)
    assert all(button.callback_data != "cart:minus:23" for row in rows for button in row)


async def test_increase_one_updates_cart_message(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:plus:23")
    session_factory = SessionFactory()
    product = SimpleNamespace(id=23)
    user = SimpleNamespace(id=17)
    keyboard = object()
    get_product = AsyncMock(return_value=product)
    get_user = AsyncMock(return_value=user)
    add_product = AsyncMock()
    view = AsyncMock(return_value=("Актуальная корзина", keyboard))

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_available_product", get_product)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "add_product", add_product)
    monkeypatch.setattr(cart, "cart_view", view)

    await cart.increase_one(callback)

    get_product.assert_awaited_once_with(session_factory.session, 23)
    get_user.assert_awaited_once_with(session_factory.session, callback.from_user)
    add_product.assert_awaited_once_with(session_factory.session, user.id, 23)
    view.assert_awaited_once_with(callback.from_user)
    callback.message.edit_text.assert_awaited_once_with("Актуальная корзина", reply_markup=keyboard)
    callback.answer.assert_awaited_once_with("Добавлено в корзину")
    assert session_factory.transaction.exited


async def test_increase_one_handles_unavailable_product(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:plus:23")
    session_factory = SessionFactory()
    get_product = AsyncMock(return_value=None)
    get_user = AsyncMock()
    add_product = AsyncMock()
    view = AsyncMock()

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_available_product", get_product)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "add_product", add_product)
    monkeypatch.setattr(cart, "cart_view", view)

    await cart.increase_one(callback)

    callback.answer.assert_awaited_once_with("Эта позиция больше недоступна.", show_alert=True)
    callback.message.edit_text.assert_not_awaited()
    get_user.assert_not_awaited()
    add_product.assert_not_awaited()
    view.assert_not_awaited()


async def test_remove_one_updates_cart_message(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:minus:23")
    session_factory = SessionFactory()
    user = SimpleNamespace(id=17)
    get_user = AsyncMock(return_value=user)
    decrease_product = AsyncMock(return_value=True)
    keyboard = object()
    view = AsyncMock(return_value=("Корзина после уменьшения", keyboard))

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "decrease_product", decrease_product)
    monkeypatch.setattr(cart, "cart_view", view)

    await cart.remove_one(callback)

    decrease_product.assert_awaited_once_with(session_factory.session, user.id, 23)
    view.assert_awaited_once_with(callback.from_user)
    callback.message.edit_text.assert_awaited_once_with("Корзина после уменьшения", reply_markup=keyboard)
    callback.answer.assert_awaited_once_with()


async def test_remove_one_handles_missing_product(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:minus:23")
    session_factory = SessionFactory()
    get_user = AsyncMock(return_value=SimpleNamespace(id=17))
    decrease_product = AsyncMock(return_value=False)
    view = AsyncMock()

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "decrease_product", decrease_product)
    monkeypatch.setattr(cart, "cart_view", view)

    await cart.remove_one(callback)

    callback.answer.assert_awaited_once_with("Позиции уже нет в корзине.", show_alert=True)
    callback.message.edit_text.assert_not_awaited()
    view.assert_not_awaited()


async def test_removing_last_product_renders_empty_cart(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:minus:23")
    session_factory = SessionFactory()
    empty_text = cart.cart_text([])
    empty_keyboard = cart_keyboard([])
    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", AsyncMock(return_value=SimpleNamespace(id=17)))
    monkeypatch.setattr(cart, "decrease_product", AsyncMock(return_value=True))
    monkeypatch.setattr(cart, "cart_view", AsyncMock(return_value=(empty_text, empty_keyboard)))

    await cart.remove_one(callback)

    callback.message.edit_text.assert_awaited_once_with(empty_text, reply_markup=empty_keyboard)


@pytest.mark.parametrize("is_available", [True, False], ids=["available", "hidden"])
async def test_remove_from_cart_deletes_product_and_refreshes_message(
    monkeypatch: pytest.MonkeyPatch,
    is_available: bool,
) -> None:
    line = SimpleNamespace(
        product=SimpleNamespace(id=23, name="Фисташка", is_available=is_available),
        quantity=5,
    )
    remove_button = next(
        button
        for row in cart_keyboard([line]).inline_keyboard
        for button in row
        if button.callback_data == "cart:remove:23"
    )
    callback = make_callback(remove_button.callback_data)
    session_factory = SessionFactory()
    user = SimpleNamespace(id=17)
    get_user = AsyncMock(return_value=user)
    remove_product = AsyncMock(return_value=True)
    keyboard = object()
    view = AsyncMock(return_value=("Корзина после удаления", keyboard))

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "remove_product_from_cart", remove_product)
    monkeypatch.setattr(cart, "cart_view", view)

    await cart.remove_from_cart(callback)

    remove_product.assert_awaited_once_with(session_factory.session, user.id, 23)
    view.assert_awaited_once_with(callback.from_user)
    callback.message.edit_text.assert_awaited_once_with("Корзина после удаления", reply_markup=keyboard)
    callback.answer.assert_awaited_once_with("Товар удалён из корзины")


async def test_remove_from_cart_handles_missing_product(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:remove:23")
    session_factory = SessionFactory()
    get_user = AsyncMock(return_value=SimpleNamespace(id=17))
    remove_product = AsyncMock(return_value=False)
    view = AsyncMock()

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", get_user)
    monkeypatch.setattr(cart, "remove_product_from_cart", remove_product)
    monkeypatch.setattr(cart, "cart_view", view)

    await cart.remove_from_cart(callback)

    callback.answer.assert_awaited_once_with("Позиции уже нет в корзине.", show_alert=True)
    callback.message.edit_text.assert_not_awaited()
    view.assert_not_awaited()


async def test_remove_from_cart_refreshes_to_empty_cart(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = make_callback("cart:remove:23")
    session_factory = SessionFactory()
    empty_text = cart.cart_text([])
    empty_keyboard = cart_keyboard([])

    monkeypatch.setattr(cart, "session_factory", session_factory)
    monkeypatch.setattr(cart, "get_or_create_user", AsyncMock(return_value=SimpleNamespace(id=17)))
    monkeypatch.setattr(cart, "remove_product_from_cart", AsyncMock(return_value=True))
    monkeypatch.setattr(cart, "cart_view", AsyncMock(return_value=(empty_text, empty_keyboard)))

    await cart.remove_from_cart(callback)

    callback.message.edit_text.assert_awaited_once_with(empty_text, reply_markup=empty_keyboard)
