from aiogram.types import User as TelegramUser
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User


async def get_or_create_user_from_telegram_data(
    session: AsyncSession,
    *,
    telegram_id: int,
    username: str | None,
    first_name: str,
) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(
            telegram_id=telegram_id,
            username=username,
            first_name=first_name,
        )
        session.add(user)
        await session.flush()
        return user

    user.username = username
    user.first_name = first_name
    await session.flush()
    return user


async def get_or_create_user(session: AsyncSession, telegram_user: TelegramUser) -> User:
    """Keep the bot-facing interface while sharing user persistence with other clients."""
    return await get_or_create_user_from_telegram_data(
        session,
        telegram_id=telegram_user.id,
        username=telegram_user.username,
        first_name=telegram_user.first_name,
    )
