from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session
from app.api.main import app
from app.api.routers import catalog as catalog_api
from app.api.session_store import create_api_session, revoke_api_session
from app.database.base import Base
from app.database.models import Category, Product
from app.database.repositories import catalog as catalog_repository


@dataclass
class FakeUser:
    id: int = 17


@dataclass
class FakeCategory:
    id: int
    slug: str
    name: str
    position: int = 0
    is_active: bool = True


@dataclass
class FakeProduct:
    id: int
    category_id: int
    slug: str
    name: str
    description: str
    price: Decimal
    photo_file_id: str | None
    position: int = 0
    is_available: bool = True
    photo_data: bytes | None = None
    photo_content_type: str | None = None


class FakeSession:
    def __init__(self, user: FakeUser | None = None) -> None:
        self.user = user or FakeUser()

    async def get(self, _model: type, user_id: int) -> FakeUser | None:
        return self.user if user_id == self.user.id else None


async def request_catalog(
    path: str,
    session: FakeSession,
    *,
    authenticated: bool = True,
) -> httpx.Response:
    async def override_db_session() -> AsyncIterator[FakeSession]:
        yield session

    previous_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = override_db_session
    access_token = None
    headers = {}
    try:
        if authenticated:
            access_token, _ = create_api_session(session.user.id)
            headers["Authorization"] = f"Bearer {access_token}"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path, headers=headers)
    finally:
        if access_token is not None:
            revoke_api_session(access_token)
        if previous_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_override


@pytest.mark.asyncio
async def test_categories_returns_active_category_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    category = FakeCategory(id=4, slug="classic", name="Классические")
    list_categories = AsyncMock(return_value=[category])
    monkeypatch.setattr(catalog_api, "list_categories", list_categories)

    response = await request_catalog("/api/v1/categories", session)

    assert response.status_code == 200
    assert response.json() == [{"id": 4, "slug": "classic", "name": "Классические"}]
    list_categories.assert_awaited_once_with(session)


@pytest.mark.asyncio
async def test_products_returns_available_product_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    product = FakeProduct(
        id=23,
        category_id=4,
        slug="pistachio",
        name="Фисташка",
        description="Нежный макарон",
        price=Decimal("499.50"),
        photo_file_id="telegram-photo-id",
    )
    list_products = AsyncMock(return_value=[product])
    monkeypatch.setattr(catalog_api, "list_public_products", list_products)

    response = await request_catalog("/api/v1/products", session)

    assert response.status_code == 200
    item = response.json()[0]
    assert {key: value for key, value in item.items() if key != "image_url"} == {
        "id": 23,
        "category_id": 4,
        "slug": "pistachio",
        "name": "Фисташка",
        "description": "Нежный макарон",
        "price": "499.50",
    }
    assert item["image_url"].startswith("/api/v1/products/23/image?v=")
    assert "photo_file_id" not in item
    assert "telegram-photo-id" not in item.values()
    assert "is_available" not in item
    assert "position" not in item
    assert "created_at" not in item
    list_products.assert_awaited_once_with(session, category_id=None)


@pytest.mark.asyncio
async def test_products_filter_by_category(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    product = FakeProduct(
        id=24,
        category_id=9,
        slug="berry",
        name="Ягодный",
        description="Описание",
        price=Decimal("450.00"),
        photo_file_id=None,
    )
    list_products = AsyncMock(return_value=[product])
    monkeypatch.setattr(catalog_api, "list_public_products", list_products)

    response = await request_catalog("/api/v1/products?category_id=9", session)

    assert response.status_code == 200
    assert [item["category_id"] for item in response.json()] == [9]
    list_products.assert_awaited_once_with(session, category_id=9)


@pytest.mark.asyncio
async def test_product_detail_returns_available_product(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    product = FakeProduct(
        id=23,
        category_id=4,
        slug="pistachio",
        name="Фисташка",
        description="Нежный макарон",
        price=Decimal("499.50"),
        photo_file_id="telegram-photo-id",
    )
    get_product = AsyncMock(return_value=product)
    monkeypatch.setattr(catalog_api, "get_public_product", get_product)

    response = await request_catalog("/api/v1/products/23", session)

    assert response.status_code == 200
    assert response.json()["id"] == 23
    assert response.json()["image_url"].startswith("/api/v1/products/23/image?v=")
    assert "photo_file_id" not in response.json()
    get_product.assert_awaited_once_with(session, 23)


@pytest.mark.asyncio
@pytest.mark.parametrize("product_id", [23, 999])
async def test_hidden_or_missing_product_detail_is_not_found(
    monkeypatch: pytest.MonkeyPatch,
    product_id: int,
) -> None:
    session = FakeSession()
    get_product = AsyncMock(return_value=None)
    monkeypatch.setattr(catalog_api, "get_public_product", get_product)

    response = await request_catalog(f"/api/v1/products/{product_id}", session)

    assert response.status_code == 404
    assert response.json()["detail"] == "Product not found"
    get_product.assert_awaited_once_with(session, product_id)


@pytest.mark.asyncio
async def test_catalog_rejects_request_without_authentication() -> None:
    response = await request_catalog(
        "/api/v1/products",
        FakeSession(),
        authenticated=False,
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_home_returns_brand_and_catalog_data(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    category = FakeCategory(id=4, slug="classic", name="Классические")
    product = FakeProduct(
        id=23,
        category_id=4,
        slug="pistachio",
        name="Фисташка",
        description="Нежный макарон",
        price=Decimal("499.50"),
        photo_file_id=None,
    )
    list_categories = AsyncMock(return_value=[category])
    list_products = AsyncMock(return_value=[product])
    monkeypatch.setattr(catalog_api, "list_categories", list_categories)
    monkeypatch.setattr(catalog_api, "list_public_products", list_products)

    response = await request_catalog("/api/v1/home", session)

    assert response.status_code == 200
    assert response.json()["brand_name"] == "Macaron Atelier"
    assert response.json()["categories"][0]["slug"] == "classic"
    assert response.json()["products"][0]["id"] == 23
    assert response.json()["products"][0]["image_url"] is None
    list_categories.assert_awaited_once_with(session)
    list_products.assert_awaited_once_with(session)


@pytest.mark.asyncio
async def test_product_image_uses_database_asset_without_telegram_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession()
    product = FakeProduct(
        id=52,
        category_id=4,
        slug="rose",
        name="Роза",
        description="Описание",
        price=Decimal("500.00"),
        photo_file_id="telegram-image-cache-test-52",
        photo_data=b"\xff\xd8\xffproduct-photo",
        photo_content_type="image/jpeg",
    )
    get_product = AsyncMock(return_value=product)
    monkeypatch.setattr(catalog_api, "get_public_product", get_product)

    first_response = await request_catalog("/api/v1/products/52/image", session)
    second_response = await request_catalog("/api/v1/products/52/image", session)

    assert first_response.status_code == 200
    assert first_response.content == product.photo_data
    assert first_response.headers["content-type"] == "image/jpeg"
    assert first_response.headers["x-content-type-options"] == "nosniff"
    assert second_response.content == product.photo_data
    assert get_product.await_count == 2


@pytest.mark.asyncio
async def test_product_image_without_photo_returns_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession()
    product = FakeProduct(
        id=53,
        category_id=4,
        slug="vanilla",
        name="Ваниль",
        description="Описание",
        price=Decimal("400.00"),
        photo_file_id=None,
    )
    monkeypatch.setattr(catalog_api, "get_public_product", AsyncMock(return_value=product))
    response = await request_catalog("/api/v1/products/53/image", session)

    assert response.status_code == 404
    assert response.json()["detail"] == "Product image not found"


@pytest.mark.asyncio
@pytest.mark.parametrize("product_id", [54, 999])
async def test_hidden_or_nonexistent_product_image_is_not_found(
    monkeypatch: pytest.MonkeyPatch,
    product_id: int,
) -> None:
    session = FakeSession()
    get_product = AsyncMock(return_value=None)
    monkeypatch.setattr(catalog_api, "get_public_product", get_product)
    response = await request_catalog(f"/api/v1/products/{product_id}/image", session)

    assert response.status_code == 404
    assert response.json()["detail"] == "Product image not found"
    get_product.assert_awaited_once_with(session, product_id, include_photo_data=True)


@pytest.mark.asyncio
async def test_product_image_rejects_request_without_authentication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_product = AsyncMock()
    monkeypatch.setattr(catalog_api, "get_public_product", get_product)

    response = await request_catalog(
        "/api/v1/products/55/image",
        FakeSession(),
        authenticated=False,
    )

    assert response.status_code == 401
    get_product.assert_not_awaited()


@pytest.mark.asyncio
async def test_product_image_waits_for_vpn_bot_to_cache_legacy_photo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    product = FakeProduct(
        id=56,
        category_id=4,
        slug="vanilla",
        name="Ваниль",
        description="Описание",
        price=Decimal("400.00"),
        photo_file_id="legacy-photo-id",
    )
    monkeypatch.setattr(catalog_api, "get_public_product", AsyncMock(return_value=product))

    response = await request_catalog("/api/v1/products/56/image", FakeSession())

    assert response.status_code == 503
    assert response.headers["retry-after"] == "10"


class SyncSessionAdapter:
    """Adapt an in-memory SQLite session to the repository's async session interface."""

    def __init__(self, session: Session) -> None:
        self.session = session

    async def scalars(self, statement: object) -> object:
        return self.session.scalars(statement)

    async def scalar(self, statement: object) -> object:
        return self.session.scalar(statement)


@pytest.mark.asyncio
async def test_public_catalog_repository_filters_hidden_rows_and_preserves_sort_order() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as sync_session:
            sync_session.add_all(
                [
                    Category(id=1, slug="active", name="Активная", position=0, is_active=True),
                    Category(id=2, slug="inactive", name="Неактивная", position=1, is_active=False),
                    Category(id=3, slug="desserts", name="Десерты", position=2, is_active=True),
                    Product(
                        id=10,
                        category_id=1,
                        slug="second",
                        name="Второй",
                        description="Описание",
                        price=Decimal("450.00"),
                        position=2,
                        is_available=True,
                    ),
                    Product(
                        id=11,
                        category_id=1,
                        slug="first",
                        name="Первый",
                        description="Описание",
                        price=Decimal("400.00"),
                        position=1,
                        is_available=True,
                    ),
                    Product(
                        id=12,
                        category_id=1,
                        slug="hidden",
                        name="Скрытый",
                        description="Описание",
                        price=Decimal("350.00"),
                        position=0,
                        is_available=False,
                    ),
                    Product(
                        id=13,
                        category_id=2,
                        slug="inactive-category",
                        name="Из неактивной категории",
                        description="Описание",
                        price=Decimal("300.00"),
                        position=0,
                        is_available=True,
                    ),
                    Product(
                        id=14,
                        category_id=3,
                        slug="dessert",
                        name="Десерт",
                        description="Описание",
                        price=Decimal("500.00"),
                        position=3,
                        is_available=True,
                    ),
                ]
            )
            sync_session.commit()
            session = SyncSessionAdapter(sync_session)

            categories = await catalog_repository.list_categories(session)  # type: ignore[arg-type]
            products = await catalog_repository.list_public_products(session)  # type: ignore[arg-type]
            desserts = await catalog_repository.list_public_products(
                session,
                category_id=3,
            )  # type: ignore[arg-type]
            hidden_product = await catalog_repository.get_public_product(
                session,
                product_id=12,
            )  # type: ignore[arg-type]
            inactive_category_product = await catalog_repository.get_public_product(
                session,
                product_id=13,
            )  # type: ignore[arg-type]

        assert [category.id for category in categories] == [1, 3]
        assert [product.id for product in products] == [11, 10, 14]
        assert [product.id for product in desserts] == [14]
        assert hidden_product is None
        assert inactive_category_product is None
    finally:
        engine.dispose()
