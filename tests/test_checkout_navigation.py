import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.filters import StateFilter

from app.handlers import cart, catalog, common, register_handlers, support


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

    def begin(self) -> Transaction:
        return Transaction(self.session)


async def test_start_clears_active_checkout_state(monkeypatch) -> None:
    state = SimpleNamespace(clear=AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock())
    get_user = AsyncMock()
    monkeypatch.setattr(common, "session_factory", SessionFactory())
    monkeypatch.setattr(common, "get_or_create_user", get_user)

    await common.start(message, state)

    state.clear.assert_awaited_once_with()
    get_user.assert_awaited_once()
    message.answer.assert_awaited_once()


async def test_catalog_and_cart_menu_actions_exit_checkout(monkeypatch) -> None:
    catalog_state = SimpleNamespace(clear=AsyncMock(), get_data=AsyncMock(return_value={}))
    catalog_message = SimpleNamespace(
        answer=AsyncMock(),
        photo=[],
        message_id=11,
        chat=SimpleNamespace(id=42),
        bot=SimpleNamespace(delete_message=AsyncMock()),
    )
    monkeypatch.setattr(catalog, "_catalog_markup", AsyncMock(return_value=("Каталог", None)))

    await catalog.catalog(catalog_message, catalog_state)

    catalog_state.clear.assert_awaited_once_with()
    catalog_message.answer.assert_awaited_once_with("Каталог", reply_markup=None)

    cart_state = SimpleNamespace(clear=AsyncMock())
    cart_message = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock())
    monkeypatch.setattr(cart, "cart_view", AsyncMock(return_value=("Корзина", None)))

    await cart.show_cart(cart_message, cart_state)

    cart_state.clear.assert_awaited_once_with()
    cart_message.answer.assert_awaited_once_with("Корзина", reply_markup=None)


async def test_support_menu_action_exits_checkout() -> None:
    state = SimpleNamespace(clear=AsyncMock())
    message = SimpleNamespace(answer=AsyncMock())

    await support.offers(message, state)

    state.clear.assert_awaited_once_with()
    message.answer.assert_awaited_once()


def test_menu_routes_are_not_gated_by_empty_fsm_state() -> None:
    def has_state_filter(router, callback) -> bool:
        handlers = [handler for handler in router.message.handlers if handler.callback is callback]
        assert handlers
        return any(
            isinstance(filter_object.callback, StateFilter)
            for handler in handlers
            for filter_object in handler.filters
        )

    assert not has_state_filter(common.router, common.start)
    assert not has_state_filter(catalog.router, catalog.catalog)
    assert not has_state_filter(cart.router, cart.show_cart)
    assert not has_state_filter(support.router, support.offers)

    registration = inspect.getsource(register_handlers)
    assert registration.index("dispatcher.include_router(support.router)") < registration.index(
        "dispatcher.include_router(checkout.router)"
    )
