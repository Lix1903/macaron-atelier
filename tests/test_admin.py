from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.handlers import admin


async def test_admin_command_clears_state(monkeypatch):
    message = SimpleNamespace(answer=AsyncMock())
    state = SimpleNamespace(clear=AsyncMock())
    keyboard = object()

    monkeypatch.setattr(admin, "admin_home_keyboard", lambda: keyboard)

    await admin.admin_home(message, state)

    state.clear.assert_awaited_once_with()
    message.answer.assert_awaited_once_with(
        "<b>Админ-панель</b>\nУправляйте каталогом и заказами.",
        reply_markup=keyboard,
    )
