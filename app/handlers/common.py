from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from app.database.repositories.users import get_or_create_user
from app.database.session import session_factory
from app.keyboards.common import main_menu
from app.texts.messages import WELCOME

router = Router(name="common")


@router.message(CommandStart())
async def start(message: Message, state: FSMContext) -> None:
    assert message.from_user is not None
    await state.clear()
    async with session_factory.begin() as session:
        await get_or_create_user(session, message.from_user)
    await message.answer(WELCOME, reply_markup=main_menu())
