from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.session_store import get_api_session_user_id, revoke_api_session
from app.database.models import User
from app.database.session import get_session

bearer_scheme = HTTPBearer(auto_error=False)


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Expose the shared SQLAlchemy session dependency to API routes."""
    async for session in get_session():
        yield session


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """Resolve the current user from a server-side opaque bearer session."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    user_id = get_api_session_user_id(credentials.credentials)
    if user_id is None:
        raise _unauthorized()

    user = await session.get(User, user_id)
    if user is None:
        revoke_api_session(credentials.credentials)
        raise _unauthorized()
    return user


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or expired API session",
        headers={"WWW-Authenticate": "Bearer"},
    )
