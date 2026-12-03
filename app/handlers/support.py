from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from app.config import get_settings
from app.texts.messages import DELIVERY_INFO, OFFER_INFO

router = Router(name="support")


@router.message(F.text == "✨ Акции")
async def offers(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(OFFER_INFO)


@router.message(F.text == "📍 Доставка и оплата")
async def delivery_info(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(DELIVERY_INFO)


@router.message(F.text == "💬 Связаться с нами")
async def contact(message: Message, state: FSMContext) -> None:
    await state.clear()
    username = get_settings().support_username
    suffix = f" Напишите: @{username.lstrip('@')}" if username else " Ответим здесь в ближайшее время."
    await message.answer("Задайте вопрос в этом чате — мы поможем." + suffix)
