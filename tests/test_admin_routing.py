from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from app.handlers import admin, orders, register_handlers
from app.states.admin import AdminCatalog


@pytest.mark.asyncio
async def test_admin_command_clears_active_state_and_registers_orders_router(monkeypatch):
    storage = MemoryStorage()
    dispatcher = Dispatcher(storage=storage)
    register_handlers(dispatcher)

    assert admin.router in dispatcher.sub_routers
    assert orders.router in dispatcher.sub_routers

    user_id = 123456789
    state = dispatcher.fsm.get_context(
        bot=SimpleNamespace(id=123456),
        chat_id=user_id,
        user_id=user_id,
    )
    await state.set_state(AdminCatalog.product_description)
    message = SimpleNamespace(answer=AsyncMock())
    keyboard = object()
    monkeypatch.setattr(admin, "admin_home_keyboard", lambda: keyboard)

    await admin.admin_home(message, state)

    assert await state.get_state() is None
    message.answer.assert_awaited_once_with(
        "<b>Админ-панель</b>\nУправляйте каталогом и заказами.",
        reply_markup=keyboard,
    )
    await storage.close()
