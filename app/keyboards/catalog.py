from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.models import Category, Product
from app.keyboards.utils import button_text
from app.services.formatting import rubles


def categories_keyboard(categories: list[Category]) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=button_text(category.name), callback_data=f"catalog:category:{category.slug}")]
        for category in categories
    ]
    buttons.append([InlineKeyboardButton(text="🧺 Открыть корзину", callback_data="cart:show")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def products_keyboard(products: list[Product]) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=button_text(f"{product.name} — {rubles(product.price)}"),
                callback_data=f"catalog:product:{product.id}",
            )
        ]
        for product in products
    ]
    buttons.append([InlineKeyboardButton(text="← К категориям", callback_data="catalog:show")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def product_keyboard(product_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🧺 Добавить в корзину", callback_data=f"cart:add:{product_id}")],
            [InlineKeyboardButton(text="← К категориям", callback_data="catalog:show")],
        ]
    )


def back_to_categories_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="← К категориям", callback_data="catalog:show")],
            [InlineKeyboardButton(text="🧺 Открыть корзину", callback_data="cart:show")],
        ]
    )
