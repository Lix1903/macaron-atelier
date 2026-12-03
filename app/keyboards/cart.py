from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.repositories.carts import CartLine
from app.keyboards.utils import button_text


def cart_keyboard(lines: list[CartLine]) -> InlineKeyboardMarkup:
    if not lines:
        return InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🍬 Открыть каталог", callback_data="catalog:show")]]
        )

    buttons: list[list[InlineKeyboardButton]] = []
    for line in lines:
        product_label = button_text(f"{line.product.name} · {line.quantity} шт.")
        if line.product.is_available:
            buttons.append(
                [
                    InlineKeyboardButton(text="➖", callback_data=f"cart:minus:{line.product.id}"),
                    InlineKeyboardButton(text=product_label, callback_data="cart:noop"),
                    InlineKeyboardButton(text="➕", callback_data=f"cart:plus:{line.product.id}"),
                ]
            )
            buttons.append(
                [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"cart:remove:{line.product.id}")]
            )
        else:
            buttons.append(
                [
                    InlineKeyboardButton(text="🗑 Удалить", callback_data=f"cart:remove:{line.product.id}"),
                    InlineKeyboardButton(
                        text=button_text(f"⚠️ {line.product.name} · {line.quantity} шт."),
                        callback_data="cart:noop",
                    ),
                ]
            )
    buttons.extend(
        [
            [InlineKeyboardButton(text="✅ Оформить заказ", callback_data="order:checkout")],
            [InlineKeyboardButton(text="🍬 Продолжить покупки", callback_data="catalog:show")],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)
