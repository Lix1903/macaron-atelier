import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import get_settings
from app.database.session import dispose_database
from app.handlers import register_handlers
from app.keyboards.common import mini_app_menu_button


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher()
    register_handlers(dispatcher)
    try:
        await bot.set_chat_menu_button(menu_button=mini_app_menu_button())
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()
        await dispose_database()


if __name__ == "__main__":
    asyncio.run(main())
