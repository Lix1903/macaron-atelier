import hashlib
import hmac
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
import pytest
from fastapi.security import HTTPAuthorizationCredentials

from app.api.dependencies import get_current_user, get_db_session
from app.api.main import app
from app.api.session_store import create_api_session, revoke_api_session
from app.config import get_settings


@dataclass
class FakeUser:
    id: int
    telegram_id: int
    username: str | None
    first_name: str


class FakeSession:
    def __init__(self, existing: FakeUser | None = None) -> None:
        self.existing = existing
        self.added: object | None = None
        self.commit_count = 0

    async def scalar(self, _statement: object) -> FakeUser | None:
        return self.existing

    def add(self, user: object) -> None:
        self.added = user

    async def flush(self) -> None:
        if self.added is not None:
            self.added.id = 701  # type: ignore[attr-defined]

    async def commit(self) -> None:
        self.commit_count += 1

    async def get(self, _model: type, user_id: int) -> FakeUser | object | None:
        if self.existing is not None and self.existing.id == user_id:
            return self.existing
        if self.added is not None and self.added.id == user_id:  # type: ignore[attr-defined]
            return self.added
        return None


def make_init_data(
    user: dict[str, object] | None = None,
    *,
    auth_date: int | None = None,
    include_user: bool = True,
) -> str:
    fields = {
        "query_id": "AAEAAExampleQuery",
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
    }
    if include_user:
        fields["user"] = json.dumps(
            user or {"id": 987654321, "first_name": "Guzel", "username": "guzel"},
            separators=(",", ":"),
        )
    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    token = get_settings().bot_token.get_secret_value().encode("utf-8")
    secret_key = hmac.new(b"WebAppData", token, hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(fields)


async def post_auth(init_data: str, fake_session: FakeSession) -> httpx.Response:
    async def override_db_session() -> AsyncIterator[FakeSession]:
        yield fake_session

    previous_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_db_session
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/api/v1/auth/telegram", json={"initData": init_data})
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_override


@pytest.mark.asyncio
async def test_telegram_auth_accepts_valid_init_data() -> None:
    response = await post_auth(make_init_data(), FakeSession())

    assert response.status_code == 200
    assert response.json()["user"] == {
        "id": 701,
        "telegram_id": 987654321,
        "username": "guzel",
        "first_name": "Guzel",
    }
    assert response.json()["token_type"] == "bearer"
    assert response.json()["expires_in"] > 0
    revoke_api_session(response.json()["access_token"])


@pytest.mark.asyncio
async def test_telegram_auth_rejects_wrong_hash() -> None:
    init_data = make_init_data()
    wrong_hash = ("0" if init_data[-64] != "0" else "1") + init_data[-63:]
    init_data = init_data[:-64] + wrong_hash
    fake_session = FakeSession()

    response = await post_auth(init_data, fake_session)

    assert response.status_code == 401
    assert fake_session.added is None
    assert fake_session.commit_count == 0


@pytest.mark.asyncio
async def test_telegram_auth_rejects_expired_auth_date() -> None:
    expired_auth_date = int(time.time()) - (15 * 60) - 1

    response = await post_auth(make_init_data(auth_date=expired_auth_date), FakeSession())

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_telegram_auth_creates_a_new_user() -> None:
    fake_session = FakeSession()

    response = await post_auth(make_init_data(), fake_session)

    assert response.status_code == 200
    assert fake_session.added is not None
    assert fake_session.added.telegram_id == 987654321  # type: ignore[attr-defined]
    assert fake_session.commit_count == 1
    revoke_api_session(response.json()["access_token"])


@pytest.mark.asyncio
async def test_telegram_auth_reuses_an_existing_user() -> None:
    user = FakeUser(id=41, telegram_id=987654321, username="old_name", first_name="Old")
    fake_session = FakeSession(existing=user)

    response = await post_auth(make_init_data(), fake_session)

    assert response.status_code == 200
    assert fake_session.added is None
    assert fake_session.commit_count == 1
    assert user.username == "guzel"
    assert user.first_name == "Guzel"
    assert response.json()["user"]["id"] == 41
    revoke_api_session(response.json()["access_token"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "init_data",
    [
        make_init_data(include_user=False),
        make_init_data(user={"id": "not-a-number", "first_name": "Guzel"}),
        make_init_data(user={"id": 123, "first_name": "   "}),
    ],
    ids=["missing-user", "invalid-id", "empty-first-name"],
)
async def test_telegram_auth_rejects_missing_or_invalid_user(init_data: str) -> None:
    response = await post_auth(init_data, FakeSession())

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_resolves_server_side_bearer_session() -> None:
    user = FakeUser(id=41, telegram_id=987654321, username="guzel", first_name="Guzel")
    fake_session = FakeSession(existing=user)
    access_token, _ = create_api_session(user.id)

    resolved_user = await get_current_user(
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=access_token),
        session=fake_session,  # type: ignore[arg-type]
    )

    assert resolved_user is user
    revoke_api_session(access_token)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "origin",
    ["http://localhost:5173", "http://127.0.0.1:5173"],
)
async def test_cors_allows_frontend_auth_preflight(origin: str) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.options(
            "/api/v1/auth/telegram",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "POST" in response.headers["access-control-allow-methods"]
