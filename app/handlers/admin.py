from decimal import Decimal, InvalidOperation
from html import escape
from uuid import uuid4

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.types import CallbackQuery, Message

from app.database.models import Category, Product
from app.database.repositories.catalog import (
    create_category,
    create_product,
    delete_product,
    get_category,
    get_product_for_admin,
    list_categories,
    list_products_for_admin,
    rename_category,
    toggle_product_availability,
    update_product,
)
from app.database.session import session_factory
from app.filters.admin import IsAdmin
from app.handlers.utils import get_callback_message
from app.keyboards.admin import (
    admin_home_keyboard,
    categories_admin_keyboard,
    category_admin_keyboard,
    delete_product_keyboard,
    product_admin_keyboard,
    product_photo_upload_keyboard,
)
from app.services.formatting import rubles
from app.services.product_images import ProductPhotoError, download_product_photo
from app.states.admin import AdminCatalog

router = Router(name="admin")


def _id_from_callback(callback: CallbackQuery) -> int | None:
    try:
        return int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        return None


def _product_text(product: Product) -> str:
    availability = "🟢 доступна покупателям" if product.is_available else "⚪ скрыта из каталога"
    photo = "добавлено" if product.photo_file_id else "не задано"
    return (
        f"<b>{escape(product.name)}</b>\n\n{escape(product.description)}\n\n"
        f"Цена: <b>{rubles(product.price)}</b>\nСтатус: {availability}\nФото: {photo}"
    )


async def _category_payload(category_id: int) -> tuple[Category | None, list[Product]]:
    async with session_factory() as session:
        category = await get_category(session, category_id)
        products = await list_products_for_admin(session, category_id) if category else []
    return category, products


async def _show_category(callback: CallbackQuery, category_id: int) -> bool:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return False
    category, products = await _category_payload(category_id)
    if category is None:
        await callback.answer("Категория не найдена.", show_alert=True)
        return False
    await message.edit_text(
        f"<b>Категория: {escape(category.name)}</b>\n\nВыберите позицию или добавьте новую.",
        reply_markup=category_admin_keyboard(category, products),
    )
    return True


async def _show_product(callback: CallbackQuery, product_id: int) -> bool:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return False
    async with session_factory() as session:
        product = await get_product_for_admin(session, product_id)
    if product is None:
        await callback.answer("Позиция не найдена.", show_alert=True)
        return False
    await message.edit_text(_product_text(product), reply_markup=product_admin_keyboard(product))
    return True


@router.message(Command("admin"), IsAdmin())
async def admin_home(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "<b>Админ-панель</b>\nУправляйте каталогом и заказами.", reply_markup=admin_home_keyboard()
    )


@router.callback_query(IsAdmin(), F.data == "admin:home")
async def admin_home_callback(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    await state.clear()
    await message.edit_text(
        "<b>Админ-панель</b>\nУправляйте каталогом и заказами.", reply_markup=admin_home_keyboard()
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data == "admin:catalog")
async def admin_catalog(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    async with session_factory() as session:
        categories = await list_categories(session)
    await message.edit_text(
        "<b>Каталог</b>\nВыберите категорию или создайте новую.",
        reply_markup=categories_admin_keyboard(categories),
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("admin:category:"))
async def admin_category(callback: CallbackQuery) -> None:
    category_id = _id_from_callback(callback)
    if category_id is None:
        await callback.answer("Не удалось открыть категорию.", show_alert=True)
        return
    shown = await _show_category(callback, category_id)
    if shown:
        await callback.answer()


@router.callback_query(IsAdmin(), F.data == "admin:category-new")
async def new_category(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    await state.clear()
    await state.set_state(AdminCatalog.category_name)
    await message.answer("Введите название новой категории. Например: «Сезонные вкусы».")
    await callback.answer()


@router.message(IsAdmin(), AdminCatalog.category_name)
async def save_new_category(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Название должно содержать минимум два символа.")
        return
    async with session_factory.begin() as session:
        category = await create_category(session, name=name, slug=f"category-{uuid4().hex[:12]}")
    await state.clear()
    await message.answer(
        f"Категория «{escape(category.name)}» создана. Откройте /admin, чтобы добавить в неё товары."
    )


@router.callback_query(IsAdmin(), F.data.startswith("admin:category-rename:"))
async def rename_category_start(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    category_id = _id_from_callback(callback)
    if category_id is None:
        await callback.answer("Не удалось открыть категорию.", show_alert=True)
        return
    category, _ = await _category_payload(category_id)
    if category is None:
        await callback.answer("Категория не найдена.", show_alert=True)
        return
    await state.clear()
    await state.update_data(category_id=category_id)
    await state.set_state(AdminCatalog.category_rename)
    await message.answer(f"Введите новое название вместо «{escape(category.name)}».")
    await callback.answer()


@router.message(IsAdmin(), AdminCatalog.category_rename)
async def rename_category_finish(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    details = await state.get_data()
    category_id = details.get("category_id")
    if len(name) < 2:
        await message.answer("Название должно содержать минимум два символа.")
        return
    if not isinstance(category_id, int):
        await state.clear()
        await message.answer("Сессия редактирования устарела. Откройте /admin снова.")
        return
    async with session_factory.begin() as session:
        category = await rename_category(session, category_id, name)
    await state.clear()
    if category is None:
        await message.answer("Категория больше не существует.")
        return
    await message.answer(f"Готово: категория теперь называется «{escape(category.name)}».")


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-new:"))
async def new_product(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    category_id = _id_from_callback(callback)
    if category_id is None:
        await callback.answer("Не удалось открыть категорию.", show_alert=True)
        return
    category, _ = await _category_payload(category_id)
    if category is None:
        await callback.answer("Категория не найдена.", show_alert=True)
        return
    await state.clear()
    await state.update_data(category_id=category_id)
    await state.set_state(AdminCatalog.product_name)
    await message.answer(
        f"Новая позиция в категории «{escape(category.name)}».\nВведите название товара."
    )
    await callback.answer()


@router.message(IsAdmin(), AdminCatalog.product_name)
async def new_product_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Название должно содержать минимум два символа.")
        return
    await state.update_data(product_name=name)
    await state.set_state(AdminCatalog.product_description)
    await message.answer("Введите описание товара. Если описания не будет, отправьте «-».")


@router.message(IsAdmin(), AdminCatalog.product_description)
async def new_product_description(message: Message, state: FSMContext) -> None:
    description = (message.text or "").strip()
    await state.update_data(product_description="" if description == "-" else description)
    await state.set_state(AdminCatalog.product_price)
    await message.answer("Введите цену в рублях. Например: 990 или 990,50.")


def _parse_price(value: str) -> Decimal | None:
    try:
        price = Decimal(value.replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    if not price.is_finite() or price <= 0 or price > Decimal("999999.99"):
        return None
    return price.quantize(Decimal("0.01"))


@router.message(IsAdmin(), AdminCatalog.product_price)
async def new_product_price(message: Message, state: FSMContext) -> None:
    price = _parse_price((message.text or "").strip())
    if price is None:
        await message.answer("Введите корректную цену, например: 990 или 990,50.")
        return
    details = await state.get_data()
    category_id = details.get("category_id")
    if not isinstance(category_id, int):
        await state.clear()
        await message.answer("Сессия добавления устарела. Откройте /admin снова.")
        return
    async with session_factory.begin() as session:
        product = await create_product(
            session,
            category_id=category_id,
            slug=f"product-{uuid4().hex[:12]}",
            name=details["product_name"],
            description=details["product_description"],
            price=price,
        )
    await state.clear()
    await message.answer(f"Позиция «{escape(product.name)}» добавлена за {rubles(product.price)}.")


@router.callback_query(IsAdmin(), F.data.startswith("admin:product:"))
async def admin_product(callback: CallbackQuery) -> None:
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось открыть позицию.", show_alert=True)
        return
    shown = await _show_product(callback, product_id)
    if shown:
        await callback.answer()


async def _start_product_edit(
    callback: CallbackQuery, state: FSMContext, *, state_name: State, prompt: str
) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось открыть позицию.", show_alert=True)
        return
    async with session_factory() as session:
        product = await get_product_for_admin(session, product_id)
    if product is None:
        await callback.answer("Позиция не найдена.", show_alert=True)
        return
    await state.clear()
    await state.update_data(product_id=product_id)
    await state.set_state(state_name)
    await message.answer(prompt.format(value=escape(product.name), price=rubles(product.price)))
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-name:"))
async def edit_product_name_start(callback: CallbackQuery, state: FSMContext) -> None:
    await _start_product_edit(
        callback,
        state,
        state_name=AdminCatalog.product_name_edit,
        prompt="Введите новое название вместо «{value}».",
    )


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-description:"))
async def edit_product_description_start(callback: CallbackQuery, state: FSMContext) -> None:
    await _start_product_edit(
        callback,
        state,
        state_name=AdminCatalog.product_description_edit,
        prompt="Введите новое описание. Текущее название: «{value}».",
    )


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-price:"))
async def edit_product_price_start(callback: CallbackQuery, state: FSMContext) -> None:
    await _start_product_edit(
        callback,
        state,
        state_name=AdminCatalog.product_price_edit,
        prompt="Введите новую цену вместо {price}.",
    )


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-photo:"))
async def edit_product_photo_start(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось открыть позицию.", show_alert=True)
        return
    async with session_factory() as session:
        product = await get_product_for_admin(session, product_id)
    if product is None:
        await callback.answer("Позиция не найдена.", show_alert=True)
        return
    await state.clear()
    await state.update_data(product_id=product_id)
    await state.set_state(AdminCatalog.product_photo_edit)
    action = "замены" if product.photo_file_id else "добавления"
    await message.answer(
        f"Отправьте фотографию товара для {action}. Текущее фото не изменится, пока новое не сохранено.",
        reply_markup=product_photo_upload_keyboard(),
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data == "admin:product-photo-cancel")
async def cancel_product_photo_edit(callback: CallbackQuery, state: FSMContext) -> None:
    product_id = (await state.get_data()).get("product_id")
    await state.clear()
    if not isinstance(product_id, int):
        await callback.answer("Сессия редактирования устарела.", show_alert=True)
        return
    shown = await _show_product(callback, product_id)
    if shown:
        await callback.answer("Изменения отменены")


@router.message(IsAdmin(), AdminCatalog.product_photo_edit, F.photo)
async def save_product_photo(message: Message, state: FSMContext) -> None:
    details = await state.get_data()
    product_id = details.get("product_id")
    if not isinstance(product_id, int):
        await state.clear()
        await message.answer("Сессия редактирования устарела. Откройте /admin снова.")
        return
    photos = message.photo
    if not photos:
        await message.answer("Отправьте изображение как фотографию или нажмите «Отмена».")
        return
    photo = max(
        photos,
        key=lambda size: (size.width * size.height, size.file_size or 0),
    )
    bot = message.bot
    if bot is None:
        await message.answer("Не удалось получить фотографию из Telegram. Текущее фото не изменено.")
        return
    try:
        photo_asset = await download_product_photo(bot, photo.file_id)
    except ProductPhotoError:
        await message.answer("Не удалось получить фотографию из Telegram. Текущее фото не изменено.")
        return
    async with session_factory.begin() as session:
        product = await update_product(
            session,
            product_id,
            photo_file_id=photo.file_id,
            photo_data=photo_asset.content,
            photo_content_type=photo_asset.content_type,
        )
    await state.clear()
    if product is None:
        await message.answer("Позиция больше не существует.")
        return
    await message.answer("Фото товара сохранено.")
    await message.answer(_product_text(product), reply_markup=product_admin_keyboard(product))


@router.message(IsAdmin(), AdminCatalog.product_photo_edit)
async def require_product_photo(message: Message) -> None:
    await message.answer(
        "Отправьте изображение как фотографию или нажмите «Отмена».",
        reply_markup=product_photo_upload_keyboard(),
    )


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-photo-delete:"))
async def delete_product_photo(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось удалить фото.", show_alert=True)
        return
    async with session_factory.begin() as session:
        product = await update_product(
            session,
            product_id,
            photo_file_id=None,
            photo_data=None,
            photo_content_type=None,
        )
    if product is None:
        await callback.answer("Позиция не найдена.", show_alert=True)
        return
    await message.edit_text(_product_text(product), reply_markup=product_admin_keyboard(product))
    await callback.answer("Фото удалено")


async def _update_product_from_state(message: Message, state: FSMContext, **fields: object) -> Product | None:
    product_id = (await state.get_data()).get("product_id")
    if not isinstance(product_id, int):
        await state.clear()
        await message.answer("Сессия редактирования устарела. Откройте /admin снова.")
        return None
    async with session_factory.begin() as session:
        product = await update_product(session, product_id, **fields)
    await state.clear()
    return product


@router.message(IsAdmin(), AdminCatalog.product_name_edit)
async def edit_product_name_finish(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Название должно содержать минимум два символа.")
        return
    product = await _update_product_from_state(message, state, name=name)
    if product:
        await message.answer(f"Название изменено: «{escape(product.name)}».")


@router.message(IsAdmin(), AdminCatalog.product_description_edit)
async def edit_product_description_finish(message: Message, state: FSMContext) -> None:
    description = (message.text or "").strip()
    product = await _update_product_from_state(
        message, state, description="" if description == "-" else description
    )
    if product:
        await message.answer("Описание обновлено.")


@router.message(IsAdmin(), AdminCatalog.product_price_edit)
async def edit_product_price_finish(message: Message, state: FSMContext) -> None:
    price = _parse_price((message.text or "").strip())
    if price is None:
        await message.answer("Введите корректную цену, например: 990 или 990,50.")
        return
    product = await _update_product_from_state(message, state, price=price)
    if product:
        await message.answer(f"Цена изменена: {rubles(product.price)}.")


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-toggle:"))
async def toggle_product(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось обновить позицию.", show_alert=True)
        return
    async with session_factory.begin() as session:
        product = await toggle_product_availability(session, product_id)
    if product is None:
        await callback.answer("Позиция не найдена.", show_alert=True)
        return
    await message.edit_text(_product_text(product), reply_markup=product_admin_keyboard(product))
    await callback.answer("Статус обновлён")


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-delete-confirm:"))
async def delete_product_confirm(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось удалить позицию.", show_alert=True)
        return
    async with session_factory.begin() as session:
        deleted = await delete_product(session, product_id)
    if not deleted:
        await callback.answer("Позиция уже удалена.", show_alert=True)
        return
    await message.edit_text(
        "Позиция удалена. Заказы с ней сохранены вместе со снимком названия и цены."
    )
    await callback.answer("Позиция удалена")


@router.callback_query(IsAdmin(), F.data.startswith("admin:product-delete:"))
async def delete_product_start(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    product_id = _id_from_callback(callback)
    if product_id is None:
        await callback.answer("Не удалось удалить позицию.", show_alert=True)
        return
    async with session_factory() as session:
        product = await get_product_for_admin(session, product_id)
    if product is None:
        await callback.answer("Позиция не найдена.", show_alert=True)
        return
    await message.edit_text(
        f"Удалить «{escape(product.name)}»? Это действие скроет её из каталога навсегда.",
        reply_markup=delete_product_keyboard(product),
    )
    await callback.answer()
