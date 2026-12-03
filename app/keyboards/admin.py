from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.models import Category, Product
from app.keyboards.utils import button_text
from app.services.formatting import rubles


def admin_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗂 Управлять каталогом", callback_data="admin:catalog")],
            [InlineKeyboardButton(text="📦 Заказы", callback_data="orders:list")],
        ]
    )


def categories_admin_keyboard(categories: list[Category]) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=button_text(f"📁 {category.name}"), callback_data=f"admin:category:{category.id}"
            )
        ]
        for category in categories
    ]
    buttons.append([InlineKeyboardButton(text="➕ Добавить категорию", callback_data="admin:category-new")])
    buttons.append([InlineKeyboardButton(text="← В админ-меню", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def category_admin_keyboard(category: Category, products: list[Product]) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=button_text(
                    f"{'🟢' if product.is_available else '⚪'} {product.name} — {rubles(product.price)}"
                ),
                callback_data=f"admin:product:{product.id}",
            )
        ]
        for product in products
    ]
    buttons.extend(
        [
            [
                InlineKeyboardButton(
                    text="➕ Добавить позицию", callback_data=f"admin:product-new:{category.id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Переименовать категорию", callback_data=f"admin:category-rename:{category.id}"
                )
            ],
            [InlineKeyboardButton(text="← Все категории", callback_data="admin:catalog")],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def product_admin_keyboard(product: Product) -> InlineKeyboardMarkup:
    availability = "⚪ Скрыть из каталога" if product.is_available else "🟢 Показать в каталоге"
    photo_action = "📷 Заменить фото" if product.photo_file_id else "📷 Добавить фото"
    buttons = [
        [InlineKeyboardButton(text="✏️ Изменить название", callback_data=f"admin:product-name:{product.id}")],
        [
            InlineKeyboardButton(
                text="📝 Изменить описание", callback_data=f"admin:product-description:{product.id}"
            )
        ],
        [InlineKeyboardButton(text="💰 Изменить цену", callback_data=f"admin:product-price:{product.id}")],
        [InlineKeyboardButton(text=photo_action, callback_data=f"admin:product-photo:{product.id}")],
    ]
    if product.photo_file_id:
        buttons.append(
            [
                InlineKeyboardButton(
                    text="🗑 Удалить фото", callback_data=f"admin:product-photo-delete:{product.id}"
                )
            ]
        )
    buttons.extend(
        [
            [InlineKeyboardButton(text=availability, callback_data=f"admin:product-toggle:{product.id}")],
            [
                InlineKeyboardButton(
                    text="🗑 Удалить позицию", callback_data=f"admin:product-delete:{product.id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="← К категории", callback_data=f"admin:category:{product.category_id}"
                )
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def delete_product_keyboard(product: Product) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Да, удалить", callback_data=f"admin:product-delete-confirm:{product.id}"
                )
            ],
            [InlineKeyboardButton(text="Отмена", callback_data=f"admin:product:{product.id}")],
        ]
    )


def product_photo_upload_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="← Отмена", callback_data="admin:product-photo-cancel")]]
    )
