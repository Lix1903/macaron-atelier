def button_text(value: str, limit: int = 64) -> str:
    """Telegram limits InlineKeyboardButton text to 64 characters."""
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"
