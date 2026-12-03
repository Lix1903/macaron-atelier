from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db_session
from app.api.schemas.auth import AuthenticatedUser, TelegramAuthRequest, TelegramAuthResponse
from app.api.session_store import API_SESSION_TTL_SECONDS, create_api_session
from app.api.telegram_auth import TelegramInitDataError, validate_telegram_init_data
from app.database.repositories.users import get_or_create_user_from_telegram_data

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/telegram", response_model=TelegramAuthResponse)
async def authenticate_telegram(
    payload: TelegramAuthRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TelegramAuthResponse:
    try:
        telegram_user = validate_telegram_init_data(payload.init_data)
    except TelegramInitDataError:
        raise HTTPException(status_code=401, detail="Invalid or expired Telegram initData") from None

    user = await get_or_create_user_from_telegram_data(
        session,
        telegram_id=telegram_user.id,
        username=telegram_user.username,
        first_name=telegram_user.first_name,
    )
    await session.commit()

    access_token, _ = create_api_session(user.id)
    return TelegramAuthResponse(
        access_token=access_token,
        expires_in=API_SESSION_TTL_SECONDS,
        user=AuthenticatedUser.model_validate(user),
    )
