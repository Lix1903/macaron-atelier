from aiogram.types import CallbackQuery, InaccessibleMessage, Message


def get_callback_message(callback: CallbackQuery) -> Message | None:
    """Return a callback's editable message when it is accessible."""
    message = callback.message
    return None if isinstance(message, InaccessibleMessage) else message
