import logging

from aiogram import Bot

from app.config import get_settings

logger = logging.getLogger(__name__)
TELEGRAM_SEND_TIMEOUT_SECONDS = 30


class NotificationConfigurationError(RuntimeError):
    """Raised when required administrator notification settings are missing."""


async def notify_admin(bot: Bot, text: str) -> None:
    try:
        await send_admin_message(bot, text)
    except Exception as error:  # noqa: BLE001 - a failed Telegram send must not fail checkout.
        logger.warning(
            "Could not send order notification to admin",
            extra={
                "error_type": type(error).__name__,
                "failure_kind": "configuration"
                if isinstance(error, NotificationConfigurationError)
                else "delivery",
            },
        )


async def send_admin_message(bot: Bot, text: str) -> bool:
    settings = get_settings()
    if settings.admin_chat_id is None or settings.admin_chat_id == 0:
        raise NotificationConfigurationError("ADMIN_CHAT_ID is missing or invalid")
    await bot.send_message(
        settings.admin_chat_id,
        text,
        request_timeout=TELEGRAM_SEND_TIMEOUT_SECONDS,
    )
    return True
