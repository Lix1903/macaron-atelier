from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def confirmation_keyboard(confirm_token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Отправить заказ", callback_data=f"order:confirm:{confirm_token}")],
            [InlineKeyboardButton(text="❌ Отменить", callback_data="order:cancel")],
        ]
    )
