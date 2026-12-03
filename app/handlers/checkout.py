from decimal import Decimal
from html import escape
from uuid import uuid4

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.database.repositories.carts import get_cart_lines
from app.database.repositories.orders import (
    NewOrder,
    UnavailableCartProductsError,
    create_order_from_cart,
)
from app.database.repositories.users import get_or_create_user
from app.database.session import session_factory
from app.handlers.utils import get_callback_message
from app.keyboards.checkout import confirmation_keyboard
from app.keyboards.common import main_menu, phone_request_menu
from app.services.formatting import order_text, rubles
from app.services.notifications import notify_admin
from app.states.checkout import Checkout

router = Router(name="checkout")


@router.callback_query(F.data == "order:checkout")
async def begin_checkout(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    async with session_factory.begin() as session:
        user = await get_or_create_user(session, callback.from_user)
        lines = await get_cart_lines(session, user.id)
    if not lines:
        await callback.answer("Сначала добавьте макароны в корзину.", show_alert=True)
        return
    await state.clear()
    await state.set_state(Checkout.name)
    await message.answer("Как к вам обращаться?")
    await callback.answer()


@router.message(Checkout.name)
async def save_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Напишите, пожалуйста, ваше имя.")
        return
    await state.update_data(name=name)
    await state.set_state(Checkout.phone)
    await message.answer(
        "Оставьте номер телефона или нажмите кнопку ниже.", reply_markup=phone_request_menu()
    )


@router.message(Checkout.phone)
async def save_phone(message: Message, state: FSMContext) -> None:
    phone = message.contact.phone_number if message.contact else (message.text or "").strip()
    if len(phone) < 5:
        await message.answer("Похоже, номер неполный. Попробуйте ещё раз.")
        return
    await state.update_data(phone=phone)
    await state.set_state(Checkout.delivery)
    await message.answer("Укажите адрес доставки или напишите «самовывоз».", reply_markup=main_menu())


@router.message(Checkout.delivery)
async def save_delivery(message: Message, state: FSMContext) -> None:
    delivery = (message.text or "").strip()
    if len(delivery) < 2:
        await message.answer("Укажите адрес или напишите «самовывоз».")
        return
    await state.update_data(delivery=delivery)
    await state.set_state(Checkout.comment)
    await message.answer(
        "Комментарий к заказу? Например, время доставки или текст для открытки. Если нет — напишите «нет»."
    )


@router.message(Checkout.comment)
async def save_comment(message: Message, state: FSMContext) -> None:
    assert message.from_user is not None
    comment = (message.text or "").strip()
    await state.update_data(comment=comment)
    details = await state.get_data()
    async with session_factory.begin() as session:
        user = await get_or_create_user(session, message.from_user)
        lines = await get_cart_lines(session, user.id)
    if not lines:
        await state.clear()
        await message.answer(
            "Корзина оказалась пустой. Добавьте позиции и начните оформление снова.", reply_markup=main_menu()
        )
        return
    total = sum((line.subtotal for line in lines), Decimal(0))
    preview = order_text(0, lines, total, details).replace("Заказ №0", "Проверьте заказ")
    confirm_token = uuid4().hex
    await state.update_data(confirm_token=confirm_token)
    await state.set_state(Checkout.confirmation)
    await message.answer(preview, reply_markup=confirmation_keyboard(confirm_token))


@router.callback_query(F.data.startswith("order:confirm:"))
async def confirm_order(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    callback_token = (callback.data or "").removeprefix("order:confirm:")
    details = await state.get_data()
    if (
        await state.get_state() != Checkout.confirmation.state
        or not callback_token
        or callback_token != details.get("confirm_token")
    ):
        await callback.answer("Подтверждение устарело. Начните оформление заново.", show_alert=True)
        return
    try:
        payload = NewOrder(
            customer_name=details["name"],
            customer_phone=details["phone"],
            delivery_address=details["delivery"],
            comment=None if details["comment"].lower() == "нет" else details["comment"],
        )
    except KeyError:
        await state.clear()
        await callback.answer("Данные оформления устарели. Начните заказ заново.", show_alert=True)
        return

    try:
        async with session_factory.begin() as session:
            user = await get_or_create_user(session, callback.from_user)
            order, lines = await create_order_from_cart(session, user, payload)
    except UnavailableCartProductsError as error:
        await state.clear()
        await callback.answer("В корзине есть скрытые товары.", show_alert=True)
        product_names = "\n".join(f"• {escape(name)}" for name in error.product_names)
        await message.answer(
            "Заказ не оформлен. Эти товары больше недоступны:\n"
            f"{product_names}\n"
            "Удалите их из корзины и повторите оформление."
        )
        return
    except ValueError:
        await state.clear()
        await callback.answer("Корзина пуста. Начните заказ заново.", show_alert=True)
        return

    await state.clear()
    submitted = order_text(
        order.id,
        lines,
        order.total,
        {
            "name": payload.customer_name,
            "phone": payload.customer_phone,
            "delivery": payload.delivery_address,
            "comment": payload.comment or "нет",
        },
    )
    await notify_admin(bot, f"<b>Новая заявка 🍬</b>\n\n{submitted}")
    await message.edit_text(
        f"<b>Спасибо! Заказ №{order.id} отправлен 🍬</b>\n"
        f"Сумма заказа: {rubles(order.total)}. Мы свяжемся с вами, чтобы подтвердить детали доставки и оплату."
    )
    await callback.answer("Заказ отправлен")


@router.callback_query(F.data == "order:confirm")
async def reject_legacy_confirmation(callback: CallbackQuery) -> None:
    await callback.answer("Подтверждение устарело. Начните оформление заново.", show_alert=True)


@router.callback_query(Checkout.confirmation, F.data == "order:cancel")
async def cancel_order(callback: CallbackQuery, state: FSMContext) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    await state.clear()
    await message.edit_text(
        "Оформление отменено. Корзина сохранена — к ней можно вернуться в любое время."
    )
    await callback.answer("Оформление отменено")


@router.message(Command("cancel"))
async def cancel_command(message: Message, state: FSMContext) -> None:
    if await state.get_state() is None:
        await message.answer("Сейчас нет активного оформления.", reply_markup=main_menu())
        return
    await state.clear()
    await message.answer("Оформление отменено. Корзина сохранена.", reply_markup=main_menu())
