from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session
from app.api.main import app
from app.api.session_store import create_api_session, revoke_api_session
from app.database.base import Base
from app.database.models import Order, OrderItem, User


class SyncSessionAdapter:
    """Small async-shaped adapter for exercising API routes against SQLite."""

    def __init__(self, session: Session) -> None:
        self.session = session

    async def get(self, model: type, identity: int) -> object | None:
        return self.session.get(model, identity)

    async def scalar(self, statement: object) -> object | None:
        return self.session.scalar(statement)

    async def scalars(self, statement: object) -> object:
        return self.session.scalars(statement)

    async def commit(self) -> None:
        self.session.commit()


@pytest.fixture
def profile_orders_db() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    session.add_all(
        [
            User(telegram_id=101, username="asya", first_name="Ася", phone="+7 900 000-00-01"),
            User(telegram_id=202, username="mira", first_name="Мира", phone=None),
        ]
    )
    session.flush()
    session.add_all(
        [
            Order(
                id=1,
                user_id=1,
                status="completed",
                customer_name="Ася",
                customer_phone="+7 900 000-00-01",
                delivery_address="Москва, ул. Садовая, 2",
                comment="Оставить у двери",
                total=Decimal("851.00"),
                created_at=datetime(2025, 1, 10, 12, 30, tzinfo=UTC),
            ),
            Order(
                id=2,
                user_id=1,
                status="new",
                customer_name="Ася",
                customer_phone="+7 900 000-00-01",
                delivery_address="Москва, ул. Садовая, 2",
                comment=None,
                total=Decimal("425.50"),
                created_at=datetime(2025, 2, 10, 12, 30, tzinfo=UTC),
            ),
            Order(
                id=3,
                user_id=2,
                status="confirmed",
                customer_name="Мира",
                customer_phone="+7 900 000-00-02",
                delivery_address="Казань",
                comment=None,
                total=Decimal("300.00"),
                created_at=datetime(2025, 3, 10, 12, 30, tzinfo=UTC),
            ),
        ]
    )
    session.flush()
    session.add_all(
        [
            OrderItem(
                order_id=1,
                product_id=None,
                product_name="Фисташка",
                unit_price=Decimal("425.50"),
                quantity=2,
            ),
            OrderItem(
                order_id=2,
                product_id=None,
                product_name="Малина",
                unit_price=Decimal("425.50"),
                quantity=1,
            ),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


async def request_api(
    path: str,
    db: Session,
    *,
    user_id: int = 1,
    method: str = "GET",
    body: dict[str, object] | None = None,
    authenticated: bool = True,
) -> httpx.Response:
    adapter = SyncSessionAdapter(db)

    async def override_db_session() -> AsyncIterator[SyncSessionAdapter]:
        yield adapter

    previous_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_db_session
    access_token: str | None = None
    headers: dict[str, str] = {}
    try:
        if authenticated:
            access_token, _ = create_api_session(user_id)
            headers["Authorization"] = f"Bearer {access_token}"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, json=body, headers=headers)
    finally:
        if access_token is not None:
            revoke_api_session(access_token)
        if previous_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_override


@pytest.mark.asyncio
async def test_profile_returns_current_users_public_fields_only(profile_orders_db: Session) -> None:
    response = await request_api("/api/v1/me", profile_orders_db)

    assert response.status_code == 200
    assert response.json() == {
        "first_name": "Ася",
        "username": "asya",
        "phone": "+7 900 000-00-01",
    }
    assert "telegram_id" not in response.json()
    assert "created_at" not in response.json()


@pytest.mark.asyncio
async def test_profile_phone_can_be_updated_without_editing_telegram_identity(profile_orders_db: Session) -> None:
    response = await request_api(
        "/api/v1/me",
        profile_orders_db,
        method="PATCH",
        body={"phone": "+7 911 111-11-11"},
    )

    user = profile_orders_db.get(User, 1)
    assert response.status_code == 200
    assert response.json()["phone"] == "+7 911 111-11-11"
    assert user is not None and (user.first_name, user.username) == ("Ася", "asya")


@pytest.mark.asyncio
async def test_profile_rejects_edits_to_telegram_identity(profile_orders_db: Session) -> None:
    response = await request_api(
        "/api/v1/me",
        profile_orders_db,
        method="PATCH",
        body={"first_name": "Другое имя", "username": "other"},
    )

    assert response.status_code == 422
    user = profile_orders_db.get(User, 1)
    assert user is not None and (user.first_name, user.username) == ("Ася", "asya")


@pytest.mark.asyncio
async def test_order_list_is_user_scoped_and_sorted_newest_first(profile_orders_db: Session) -> None:
    response = await request_api("/api/v1/orders", profile_orders_db)

    assert response.status_code == 200
    payload = response.json()
    assert [item["id"] for item in payload] == [2, 1]
    assert [item["status"] for item in payload] == ["new", "completed"]
    assert [item["total"] for item in payload] == ["425.50", "851.00"]
    assert all("user_id" not in item for item in payload)


@pytest.mark.asyncio
async def test_order_list_supports_bounded_pagination(profile_orders_db: Session) -> None:
    response = await request_api("/api/v1/orders?limit=1&offset=1", profile_orders_db)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [1]


@pytest.mark.asyncio
async def test_order_detail_returns_saved_snapshots_and_checkout_data(profile_orders_db: Session) -> None:
    response = await request_api("/api/v1/orders/1", profile_orders_db)

    assert response.status_code == 200
    assert response.json() == {
        "id": 1,
        "created_at": "2025-01-10T12:30:00",
        "status": "completed",
        "customer_name": "Ася",
        "customer_phone": "+7 900 000-00-01",
        "delivery_address": "Москва, ул. Садовая, 2",
        "comment": "Оставить у двери",
        "items": [
            {
                "name": "Фисташка",
                "quantity": 2,
                "unit_price": "425.50",
                "subtotal": "851.00",
            }
        ],
        "total": "851.00",
        "payment_status": "pending",
        "can_pay": False,
        "payment_url": None,
    }


@pytest.mark.asyncio
async def test_order_detail_does_not_return_another_users_order(profile_orders_db: Session) -> None:
    response = await request_api("/api/v1/orders/3", profile_orders_db, user_id=1)

    assert response.status_code == 404
    assert response.json()["detail"] == "Order not found"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/me"),
        ("PATCH", "/api/v1/me"),
        ("GET", "/api/v1/orders"),
        ("GET", "/api/v1/orders/1"),
    ],
)
async def test_profile_and_order_endpoints_require_authentication(
    profile_orders_db: Session, method: str, path: str
) -> None:
    response = await request_api(
        path,
        profile_orders_db,
        method=method,
        body={"phone": "+7 911 111-11-11"} if method == "PATCH" else None,
        authenticated=False,
    )

    assert response.status_code == 401
