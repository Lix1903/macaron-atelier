from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session
from app.api.main import app
from app.api.session_store import create_api_session, revoke_api_session
from app.database.base import Base
from app.database.models import Category, Product, User


class SyncSessionAdapter:
    """Small async-shaped adapter so API routes can be tested against SQLite."""

    def __init__(self, session: Session) -> None:
        self.session = session

    async def get(self, model: type, identity: int) -> object | None:
        return self.session.get(model, identity)

    async def scalar(self, statement: object) -> object | None:
        return self.session.scalar(statement)

    async def execute(self, statement: object) -> object:
        return self.session.execute(statement)

    def add(self, entity: object) -> None:
        self.session.add(entity)

    async def flush(self) -> None:
        self.session.flush()

    async def delete(self, entity: object) -> None:
        self.session.delete(entity)

    async def commit(self) -> None:
        self.session.commit()


@pytest.fixture
def cart_db() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    first_user = User(telegram_id=101, first_name="Ася")
    second_user = User(telegram_id=202, first_name="Мира")
    category = Category(slug="classic", name="Классические", is_active=True)
    session.add_all([first_user, second_user, category])
    session.flush()
    product = Product(
        category_id=category.id,
        slug="pistachio",
        name="Фисташка",
        description="Нежный макарон",
        price=Decimal("425.50"),
        photo_file_id="telegram-secret-file-id",
        is_available=True,
    )
    session.add(product)
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


async def request_cart(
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
async def test_get_empty_cart_returns_exact_zero() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    db.add(User(telegram_id=101, first_name="Ася"))
    db.commit()
    try:
        response = await request_cart("/api/v1/cart", db)
    finally:
        db.close()
        engine.dispose()

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": "0.00"}


@pytest.mark.asyncio
async def test_add_cart_item_uses_server_price_and_never_returns_telegram_file_id(cart_db: Session) -> None:
    response = await request_cart("/api/v1/cart/items", cart_db, method="POST", body={"product_id": 1})

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"] == [
        {
            "product_id": 1,
            "name": "Фисташка",
            "quantity": 1,
            "price": "425.50",
            "subtotal": "425.50",
            "is_available": True,
            "image_url": payload["items"][0]["image_url"],
        }
    ]
    assert payload["total"] == "425.50"
    assert payload["items"][0]["image_url"].startswith("/api/v1/products/1/image?v=")
    assert "photo_file_id" not in payload["items"][0]
    assert "telegram-secret-file-id" not in response.text


@pytest.mark.asyncio
async def test_quantity_can_be_set_to_increase_or_decrease_and_total_is_server_calculated(
    cart_db: Session,
) -> None:
    await request_cart("/api/v1/cart/items", cart_db, method="POST", body={"product_id": 1})
    increased = await request_cart(
        "/api/v1/cart/items/1",
        cart_db,
        method="PATCH",
        body={"quantity": 4},
    )
    decreased = await request_cart(
        "/api/v1/cart/items/1",
        cart_db,
        method="PATCH",
        body={"quantity": 2},
    )

    assert increased.status_code == 200
    assert increased.json()["items"][0]["quantity"] == 4
    assert increased.json()["total"] == "1702.00"
    assert decreased.status_code == 200
    assert decreased.json()["items"][0]["quantity"] == 2
    assert decreased.json()["total"] == "851.00"


@pytest.mark.asyncio
async def test_delete_removes_item(cart_db: Session) -> None:
    await request_cart("/api/v1/cart/items", cart_db, method="POST", body={"product_id": 1})

    response = await request_cart("/api/v1/cart/items/1", cart_db, method="DELETE")

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": "0.00"}


@pytest.mark.asyncio
async def test_unavailable_item_remains_visible_without_contributing_to_total(cart_db: Session) -> None:
    await request_cart("/api/v1/cart/items", cart_db, method="POST", body={"product_id": 1})
    product = cart_db.get(Product, 1)
    assert product is not None
    product.is_available = False
    cart_db.commit()

    response = await request_cart("/api/v1/cart", cart_db)
    update = await request_cart(
        "/api/v1/cart/items/1",
        cart_db,
        method="PATCH",
        body={"quantity": 2},
    )
    removal = await request_cart("/api/v1/cart/items/1", cart_db, method="DELETE")

    assert response.status_code == 200
    assert response.json()["items"][0]["is_available"] is False
    assert response.json()["items"][0]["subtotal"] == "425.50"
    assert response.json()["total"] == "0.00"
    assert update.status_code == 409
    assert removal.status_code == 200
    assert removal.json()["items"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailability", ["product", "category"])
async def test_hidden_product_cannot_be_added_to_cart(cart_db: Session, unavailability: str) -> None:
    if unavailability == "product":
        product = cart_db.get(Product, 1)
        assert product is not None
        product.is_available = False
    else:
        category = cart_db.get(Category, 1)
        assert category is not None
        category.is_active = False
    cart_db.commit()

    response = await request_cart("/api/v1/cart/items", cart_db, method="POST", body={"product_id": 1})

    assert response.status_code == 404
    assert (await request_cart("/api/v1/cart", cart_db)).json() == {"items": [], "total": "0.00"}


@pytest.mark.asyncio
async def test_product_price_is_refreshed_from_database(cart_db: Session) -> None:
    await request_cart("/api/v1/cart/items", cart_db, method="POST", body={"product_id": 1})
    product = cart_db.get(Product, 1)
    assert product is not None
    product.price = Decimal("499.95")
    cart_db.commit()

    response = await request_cart("/api/v1/cart", cart_db)

    assert response.json()["items"][0]["price"] == "499.95"
    assert response.json()["items"][0]["subtotal"] == "499.95"
    assert response.json()["total"] == "499.95"


@pytest.mark.asyncio
async def test_cart_is_isolated_by_user(cart_db: Session) -> None:
    await request_cart("/api/v1/cart/items", cart_db, user_id=1, method="POST", body={"product_id": 1})

    other_cart = await request_cart("/api/v1/cart", cart_db, user_id=2)
    other_delete = await request_cart("/api/v1/cart/items/1", cart_db, user_id=2, method="DELETE")
    other_update = await request_cart(
        "/api/v1/cart/items/1",
        cart_db,
        user_id=2,
        method="PATCH",
        body={"quantity": 8},
    )
    owner_cart = await request_cart("/api/v1/cart", cart_db, user_id=1)

    assert other_cart.json() == {"items": [], "total": "0.00"}
    assert other_delete.status_code == 404
    assert other_update.status_code == 404
    assert len(owner_cart.json()["items"]) == 1


@pytest.mark.asyncio
async def test_cart_rejects_unauthenticated_requests() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    try:
        response = await request_cart("/api/v1/cart", db, authenticated=False)
    finally:
        db.close()
        engine.dispose()

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
@pytest.mark.parametrize("quantity", [0, 100])
async def test_cart_rejects_quantity_outside_server_limits(cart_db: Session, quantity: int) -> None:
    response = await request_cart(
        "/api/v1/cart/items/1",
        cart_db,
        method="PATCH",
        body={"quantity": quantity},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_cart_rejects_client_supplied_price(cart_db: Session) -> None:
    response = await request_cart(
        "/api/v1/cart/items",
        cart_db,
        method="POST",
        body={"product_id": 1, "price": "0.01"},
    )

    assert response.status_code == 422
