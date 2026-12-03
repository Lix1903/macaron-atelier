from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InputMediaPhoto, Message

from app.database.repositories.catalog import (
    get_available_product,
    get_category_by_slug,
    list_available_products,
    list_categories,
)
from app.database.session import session_factory
from app.handlers.utils import get_callback_message
from app.keyboards.catalog import (
    back_to_categories_keyboard,
    categories_keyboard,
    product_keyboard,
    products_keyboard,
)
from app.services.formatting import rubles
from app.texts.messages import CATALOG_EMPTY, CATALOG_TITLE

router = Router(name="catalog")
PHOTO_CAPTION_LIMIT = 1024
MESSAGE_TEXT_CHUNK_LIMIT = 3500


def _split_text(text: str, limit: int = MESSAGE_TEXT_CHUNK_LIMIT) -> list[str]:
    """Split text below Telegram's message limit, accounting for UTF-16 code units."""
    chunks: list[str] = []
    current: list[str] = []
    current_units = 0
    for character in text:
        units = len(character.encode("utf-16-le")) // 2
        if current and current_units + units > limit:
            chunks.append("".join(current))
            current = []
            current_units = 0
        current.append(character)
        current_units += units
    if current:
        chunks.append("".join(current))
    return chunks


async def _clear_catalog_messages(message: Message, state: FSMContext) -> bool:
    """Remove auxiliary product text and any current photo before showing a text screen."""
    data = await state.get_data()
    message_ids = set(data.get("catalog_description_message_ids", []))
    photo_message_id = data.get("catalog_photo_message_id")
    if isinstance(photo_message_id, int):
        message_ids.add(photo_message_id)
    has_photo = bool(message.photo)
    if has_photo:
        message_ids.add(message.message_id)
    bot = message.bot
    if bot is not None:
        for message_id in message_ids:
            try:
                await bot.delete_message(chat_id=message.chat.id, message_id=message_id)
            except TelegramBadRequest:
                # A duplicate or stale navigation callback may refer to an already-deleted message.
                pass
    await state.clear()
    return has_photo


async def _clear_catalog_auxiliary_text(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    message_ids = set(data.get("catalog_description_message_ids", []))
    photo_message_id = data.get("catalog_photo_message_id")
    if isinstance(photo_message_id, int):
        message_ids.add(photo_message_id)
    bot = message.bot
    if bot is not None:
        for message_id in message_ids:
            try:
                await bot.delete_message(chat_id=message.chat.id, message_id=message_id)
            except TelegramBadRequest:
                pass
    await state.clear()


async def _catalog_markup() -> tuple[str, InlineKeyboardMarkup | None]:
    async with session_factory() as session:
        categories = await list_categories(session)
    return (CATALOG_TITLE, categories_keyboard(categories)) if categories else (CATALOG_EMPTY, None)


@router.message(Command("catalog"))
@router.message(F.text == "🍬 Каталог")
async def catalog(message: Message, state: FSMContext) -> None:
    await _clear_catalog_auxiliary_text(message, state)
    text, keyboard = await _catalog_markup()
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data == "catalog:show")
async def catalog_callback(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    came_from_photo = await _clear_catalog_messages(message, state)
    text, keyboard = await _catalog_markup()
    if came_from_photo:
        await message.answer(text, reply_markup=keyboard)
    else:
        await message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("catalog:category:"))
async def category(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    came_from_photo = await _clear_catalog_messages(message, state)
    slug = (callback.data or "").rsplit(":", 1)[1]
    async with session_factory() as session:
        category_item = await get_category_by_slug(session, slug)
        products = await list_available_products(session, slug)
    if category_item is None:
        await callback.answer("Категория больше недоступна.", show_alert=True)
        return
    text: str
    keyboard: InlineKeyboardMarkup
    if not products:
        text = f"<b>{escape(category_item.name)}</b>\nСкоро здесь появятся позиции."
        keyboard = back_to_categories_keyboard()
    else:
        text = f"<b>{escape(category_item.name)}</b>\nВыберите позицию, чтобы увидеть описание."
        keyboard = products_keyboard(products)
    if came_from_photo:
        await message.answer(text, reply_markup=keyboard)
    else:
        await message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("catalog:product:"))
async def product(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    await _clear_catalog_auxiliary_text(message, state)
    try:
        product_id = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer("Не удалось открыть позицию.", show_alert=True)
        return
    async with session_factory() as session:
        product_item = await get_available_product(session, product_id)
    if product_item is None:
        await callback.answer("Эта позиция больше недоступна.", show_alert=True)
        return
    text = (
        f"<b>{escape(product_item.name)}</b>\n\n{escape(product_item.description)}\n\n"
        f"<b>{rubles(product_item.price)}</b>"
    )
    if product_item.photo_file_id is None:
        await message.edit_text(text, reply_markup=product_keyboard(product_item.id))
    elif len(text) <= PHOTO_CAPTION_LIMIT:
        await message.edit_media(
            media=InputMediaPhoto(
                media=product_item.photo_file_id,
                caption=text,
                parse_mode="HTML",
            ),
            reply_markup=product_keyboard(product_item.id),
        )
        await state.update_data(catalog_photo_message_id=message.message_id)
    else:
        photo_caption = f"<b>{escape(product_item.name)}</b>\n\n<b>{rubles(product_item.price)}</b>"
        description_messages = []
        description_chunks = _split_text(product_item.description)
        for index, chunk in enumerate(description_chunks):
            prefix = "<b>Описание</b>\n\n" if index == 0 else ""
            sent_message = await message.answer(f"{prefix}{escape(chunk)}")
            description_messages.append(sent_message.message_id)
        await state.update_data(
            catalog_photo_message_id=message.message_id,
            catalog_description_message_ids=description_messages,
        )
        await message.edit_media(
            media=InputMediaPhoto(
                media=product_item.photo_file_id,
                caption=photo_caption,
                parse_mode="HTML",
            ),
            reply_markup=product_keyboard(product_item.id),
        )
    await callback.answer()
