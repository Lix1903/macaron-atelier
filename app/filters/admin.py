from aiogram.filters import Filter
from aiogram.types import CallbackQuery, Message

from app.config import get_settings


class IsAdmin(Filter):
    """Lets only the configured owner operate the private administration menu."""

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        admin_id = get_settings().admin_chat_id
        return bool(admin_id and event.from_user and event.from_user.id == admin_id)
