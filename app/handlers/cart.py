from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.types import User as TelegramUser

from app.database.repositories.carts import (
    add_product,
    decrease_product,
    get_cart_lines,
    remove_product_from_cart,
)
from app.database.repositories.catalog import get_available_product
from app.database.repositories.users import get_or_create_user
from app.database.session import session_factory
from app.handlers.utils import get_callback_message
from app.keyboards.cart import cart_keyboard
from app.services.formatting import cart_text

router = Router(name="cart")


async def cart_view(telegram_user: TelegramUser) -> tuple[str, InlineKeyboardMarkup]:
    """Load a cart using the database user's primary key, not a Telegram ID."""
    async with session_factory.begin() as session:
        user = await get_or_create_user(session, telegram_user)
        lines = await get_cart_lines(session, user.id)
    return cart_text(lines), cart_keyboard(lines)


@router.message(F.text == "🧺 Корзина")
async def show_cart(message: Message, state: FSMContext) -> None:
    assert message.from_user is not None
    await state.clear()
    text, keyboard = await cart_view(message.from_user)
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data == "cart:show")
async def show_cart_callback(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    await state.clear()
    text, keyboard = await cart_view(callback.from_user)
    await message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("cart:add:"))
async def add_to_cart(callback: CallbackQuery) -> None:
    assert callback.from_user is not None
    try:
        product_id = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer("Не удалось добавить позицию.", show_alert=True)
        return
    async with session_factory.begin() as session:
        product = await get_available_product(session, product_id)
        if product is None:
            await callback.answer("Эта позиция больше недоступна.", show_alert=True)
            return
        user = await get_or_create_user(session, callback.from_user)
        await add_product(session, user.id, product_id)
    await callback.answer("Добавлено в корзину")


@router.callback_query(F.data.startswith("cart:plus:"))
async def increase_one(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    try:
        product_id = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer("Не удалось изменить корзину.", show_alert=True)
        return
    async with session_factory.begin() as session:
        product = await get_available_product(session, product_id)
        if product is None:
            await callback.answer("Эта позиция больше недоступна.", show_alert=True)
            return
        user = await get_or_create_user(session, callback.from_user)
        await add_product(session, user.id, product_id)
    text, keyboard = await cart_view(callback.from_user)
    await message.edit_text(text, reply_markup=keyboard)
    await callback.answer("Добавлено в корзину")


@router.callback_query(F.data.startswith("cart:minus:"))
async def remove_one(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    try:
        product_id = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer("Не удалось изменить корзину.", show_alert=True)
        return
    async with session_factory.begin() as session:
        user = await get_or_create_user(session, callback.from_user)
        changed = await decrease_product(session, user.id, product_id)
    if not changed:
        await callback.answer("Позиции уже нет в корзине.", show_alert=True)
        return
    text, keyboard = await cart_view(callback.from_user)
    await message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("cart:remove:"))
async def remove_from_cart(callback: CallbackQuery) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    try:
        product_id = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer("Не удалось удалить позицию.", show_alert=True)
        return
    async with session_factory.begin() as session:
        user = await get_or_create_user(session, callback.from_user)
        removed = await remove_product_from_cart(session, user.id, product_id)
    if not removed:
        await callback.answer("Позиции уже нет в корзине.", show_alert=True)
        return
    text, keyboard = await cart_view(callback.from_user)
    await message.edit_text(text, reply_markup=keyboard)
    await callback.answer("Товар удалён из корзины")


@router.callback_query(F.data == "cart:noop")
async def noop(callback: CallbackQuery) -> None:
    await callback.answer()
