import hashlib
import secrets
import time
from dataclasses import dataclass

API_SESSION_TTL_SECONDS = 30 * 24 * 60 * 60


@dataclass(frozen=True)
class ApiSession:
    user_id: int
    expires_at: int


_sessions: dict[str, ApiSession] = {}


def create_api_session(user_id: int, *, now: int | None = None) -> tuple[str, int]:
    current_time = int(time.time()) if now is None else now
    expires_at = current_time + API_SESSION_TTL_SECONDS

    for token_hash, session in tuple(_sessions.items()):
        if session.expires_at <= current_time:
            del _sessions[token_hash]

    access_token = secrets.token_urlsafe(32)
    _sessions[_token_digest(access_token)] = ApiSession(user_id=user_id, expires_at=expires_at)
    return access_token, expires_at


def get_api_session_user_id(access_token: str, *, now: int | None = None) -> int | None:
    current_time = int(time.time()) if now is None else now
    digest = _token_digest(access_token)
    session = _sessions.get(digest)
    if session is None:
        return None
    if session.expires_at <= current_time:
        del _sessions[digest]
        return None
    return session.user_id


def revoke_api_session(access_token: str) -> None:
    _sessions.pop(_token_digest(access_token), None)


def _token_digest(access_token: str) -> str:
    return hashlib.sha256(access_token.encode("utf-8")).hexdigest()
