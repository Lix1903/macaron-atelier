from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session
from app.api.main import app
from app.api.session_store import create_api_session, revoke_api_session
from app.database.base import Base
from app.database.models import Cart, CartItem, Category, Order, OrderItem, OrderNotification, Product, User

CHECKOUT = {
    "customer_name": "Анна",
    "customer_phone": "+7 900 000-00-00",
    "delivery_address": "Москва, ул. Пушкина, 1",
    "comment": "К открытке — с любовью",
}


class SyncSessionAdapter:
    """Small async-shaped adapter for exercising API routes against SQLite."""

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

    async def commit(self) -> None:
        self.session.commit()


@pytest.fixture
def orders_db() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    session.add_all(
        [
            User(telegram_id=101, first_name="Ася"),
            User(telegram_id=202, first_name="Мира"),
            Category(slug="classic", name="Классические", is_active=True),
        ]
    )
    session.flush()
    category = session.scalar(select(Category).where(Category.slug == "classic"))
    assert category is not None
    session.add_all(
        [
            Product(
                category_id=category.id,
                slug="pistachio",
                name="Фисташка",
                description="Нежный макарон",
                price=Decimal("425.50"),
                is_available=True,
            ),
            Product(
                category_id=category.id,
                slug="raspberry",
                name="Малина",
                description="Ягодный макарон",
                price=Decimal("300.00"),
                is_available=True,
            ),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def add_to_cart(db: Session, *, user_id: int = 1, product_id: int = 1, quantity: int = 1) -> None:
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.flush()
    db.add(CartItem(cart_id=cart.id, product_id=product_id, quantity=quantity))
    db.commit()


@pytest.fixture
def order_request(monkeypatch: pytest.MonkeyPatch) -> tuple[Callable[..., object], AsyncMock]:
    del monkeypatch
    notification = AsyncMock()

    async def request(
        path: str,
        db: Session,
        *,
        user_id: int = 1,
        body: dict[str, object] | None = None,
        authenticated: bool = True,
    ) -> httpx.Response:
        adapter = SyncSessionAdapter(db)

        async def override_db_session() -> AsyncIterator[SyncSessionAdapter]:
            yield adapter

        previous_db = app.dependency_overrides.get(get_db_session)
        app.dependency_overrides[get_db_session] = override_db_session
        access_token: str | None = None
        headers: dict[str, str] = {}
        try:
            if authenticated:
                access_token, _ = create_api_session(user_id)
                headers["Authorization"] = f"Bearer {access_token}"
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.post(path, json=body, headers=headers)
        finally:
            if access_token is not None:
                revoke_api_session(access_token)
            if previous_db is None:
                app.dependency_overrides.pop(get_db_session, None)
            else:
                app.dependency_overrides[get_db_session] = previous_db

    return request, notification


@pytest.mark.asyncio
async def test_successful_order_uses_existing_checkout_and_returns_server_total(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, _ = order_request
    add_to_cart(orders_db, quantity=2)

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)

    assert response.status_code == 201
    assert response.json() == {
        "id": 1,
        "total": "851.00",
        "payment_status": "pending",
        "can_pay": True,
    }


@pytest.mark.asyncio
async def test_checkout_uses_current_price_instead_of_cart_or_client_price(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, _ = order_request
    add_to_cart(orders_db, quantity=2)
    product = orders_db.get(Product, 1)
    assert product is not None
    product.price = Decimal("499.95")
    orders_db.commit()

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)

    assert response.status_code == 201
    assert response.json()["total"] == "999.90"


@pytest.mark.asyncio
async def test_order_item_stores_current_product_snapshot(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, _ = order_request
    add_to_cart(orders_db)
    product = orders_db.get(Product, 1)
    assert product is not None
    product.name = "Фисташка новая"
    product.price = Decimal("510.25")
    orders_db.commit()

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)
    snapshot = orders_db.scalar(select(OrderItem))

    assert response.status_code == 201
    assert snapshot is not None
    assert (snapshot.product_name, snapshot.unit_price, snapshot.quantity) == (
        "Фисташка новая",
        Decimal("510.25"),
        1,
    )


@pytest.mark.asyncio
async def test_cart_is_cleared_only_after_success(orders_db: Session, order_request) -> None:
    request, _ = order_request
    add_to_cart(orders_db)

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)

    assert response.status_code == 201
    assert orders_db.scalar(select(CartItem)) is None


@pytest.mark.asyncio
async def test_successful_order_persists_admin_notification_for_worker(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, notification_task = order_request
    add_to_cart(orders_db)

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)
    notification = orders_db.scalar(select(OrderNotification))

    assert response.status_code == 201
    notification_task.assert_not_awaited()
    assert notification is not None
    assert notification.message.startswith("<b>Новая заявка 🍬</b>")
    assert "Заказ №1" in notification.message


@pytest.mark.asyncio
async def test_order_and_notification_outbox_commit_atomically_for_worker(
    orders_db: Session,
    order_request: tuple[Callable[..., object], AsyncMock],
) -> None:
    from app.api.routers.orders import create_order
    from app.api.schemas.orders import OrderCreateRequest

    _, notification_task = order_request
    add_to_cart(orders_db)
    user = orders_db.get(User, 1)
    assert user is not None
    result = await create_order(
        OrderCreateRequest(**CHECKOUT),
        SyncSessionAdapter(orders_db),
        user,
    )

    saved_order = orders_db.get(Order, result.id)
    outbox_entry = orders_db.scalar(select(OrderNotification).where(OrderNotification.order_id == result.id))
    assert saved_order is not None
    assert outbox_entry is not None
    assert orders_db.scalar(select(CartItem)) is None
    notification_task.assert_not_awaited()


@pytest.mark.asyncio
async def test_order_commit_failure_keeps_cart_and_does_not_schedule_notification(
    orders_db: Session,
    order_request: tuple[Callable[..., object], AsyncMock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, notification_task = order_request
    add_to_cart(orders_db)

    async def fail_commit(_self: SyncSessionAdapter) -> None:
        raise RuntimeError("database commit failed")

    monkeypatch.setattr(SyncSessionAdapter, "commit", fail_commit)
    response = await order_request[0]("/api/v1/orders", orders_db, body=CHECKOUT)
    orders_db.rollback()

    assert response.status_code == 500
    assert orders_db.scalar(select(Order)) is None
    assert orders_db.scalar(select(OrderNotification)) is None
    assert orders_db.scalar(select(CartItem)) is not None
    notification_task.assert_not_awaited()


@pytest.mark.asyncio
async def test_hidden_product_rejects_checkout_and_preserves_cart(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, notification = order_request
    add_to_cart(orders_db)
    product = orders_db.get(Product, 1)
    assert product is not None
    product.is_available = False
    orders_db.commit()

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "unavailable_products"
    assert response.json()["detail"]["products"] == ["Фисташка"]
    assert orders_db.scalar(select(Order)) is None
    assert orders_db.scalar(select(CartItem)) is not None
    notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_unavailable_product_prevents_partial_order_for_other_available_lines(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, notification = order_request
    add_to_cart(orders_db, product_id=1)
    add_to_cart(orders_db, product_id=2)
    product = orders_db.get(Product, 2)
    assert product is not None
    product.is_available = False
    orders_db.commit()

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT)

    assert response.status_code == 409
    assert response.json()["detail"]["products"] == ["Малина"]
    assert orders_db.scalar(select(Order)) is None
    assert len(list(orders_db.scalars(select(CartItem)))) == 2
    notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_repeated_confirmation_does_not_create_duplicate_order(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, notification = order_request
    add_to_cart(orders_db)

    first = await request("/api/v1/orders", orders_db, body=CHECKOUT)
    repeated = await request("/api/v1/orders", orders_db, body=CHECKOUT)

    assert first.status_code == 201
    assert repeated.status_code == 409
    assert repeated.json()["detail"]["code"] == "cart_empty"
    assert len(list(orders_db.scalars(select(Order)))) == 1
    notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_checkout_is_scoped_to_authenticated_users_cart(
    orders_db: Session, order_request: tuple[Callable[..., object], AsyncMock]
) -> None:
    request, _ = order_request
    add_to_cart(orders_db, user_id=1)

    response = await request("/api/v1/orders", orders_db, user_id=2, body=CHECKOUT)

    assert response.status_code == 409
    assert orders_db.scalar(select(Order)) is None
    assert len(list(orders_db.scalars(select(CartItem)))) == 1


@pytest.mark.asyncio
async def test_checkout_rejects_unauthenticated_request(orders_db: Session, order_request) -> None:
    request, _ = order_request
    add_to_cart(orders_db)

    response = await request("/api/v1/orders", orders_db, body=CHECKOUT, authenticated=False)

    assert response.status_code == 401
    assert orders_db.scalar(select(Order)) is None


@pytest.mark.asyncio
async def test_checkout_rejects_client_commercial_values(orders_db: Session, order_request) -> None:
    request, _ = order_request
    add_to_cart(orders_db)

    response = await request(
        "/api/v1/orders",
        orders_db,
        body={**CHECKOUT, "total": "0.01", "price": "0.01"},
    )

    assert response.status_code == 422
    assert orders_db.scalar(select(Order)) is None
