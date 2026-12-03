from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.schemas.profile import ProfilePatchRequest, ProfileResponse
from app.database.models import User

router = APIRouter(dependencies=[Depends(get_current_user)], tags=["profile"])


@router.get("/me", response_model=ProfileResponse)
async def get_profile(user: Annotated[User, Depends(get_current_user)]) -> ProfileResponse:
    return ProfileResponse(first_name=user.first_name, username=user.username, phone=user.phone)


@router.patch("/me", response_model=ProfileResponse)
async def update_profile(
    body: ProfilePatchRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProfileResponse:
    user.phone = body.phone
    await session.commit()
    return ProfileResponse(first_name=user.first_name, username=user.username, phone=user.phone)
