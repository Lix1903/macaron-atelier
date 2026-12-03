import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import get_args
from unittest.mock import AsyncMock, Mock

import sqlalchemy as sa

from app.database.models import Product
from app.database.repositories.catalog import create_product

MIGRATION_PATH = (
    Path(__file__).parents[1] / "alembic" / "versions" / "20261015_01_add_product_photo_file_id.py"
)


def load_photo_migration():
    spec = importlib.util.spec_from_file_location("add_product_photo_file_id", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_product_photo_file_id_is_nullable_text() -> None:
    column = Product.__table__.c.photo_file_id

    assert isinstance(column.type, sa.Text)
    assert column.nullable is True
    photo_annotation = Product.__annotations__["photo_file_id"]
    assert get_args(photo_annotation)[0] == str | None


def test_photo_migration_adds_nullable_column_and_follows_initial_schema(monkeypatch) -> None:
    migration = load_photo_migration()
    add_column = Mock()
    monkeypatch.setattr(migration.op, "add_column", add_column)

    migration.upgrade()

    assert migration.revision == "20261015_01"
    assert migration.down_revision == "20261010_01"
    add_column.assert_called_once()
    table_name, column = add_column.call_args.args
    assert table_name == "products"
    assert column.name == "photo_file_id"
    assert isinstance(column.type, sa.Text)
    assert column.nullable is True


def test_photo_migration_downgrade_drops_only_photo_column(monkeypatch) -> None:
    migration = load_photo_migration()
    drop_column = Mock()
    monkeypatch.setattr(migration.op, "drop_column", drop_column)

    migration.downgrade()

    drop_column.assert_called_once_with("products", "photo_file_id")


async def test_create_product_accepts_photo_file_id() -> None:
    session = SimpleNamespace(add=Mock(), flush=AsyncMock())

    product = await create_product(
        session,
        category_id=3,
        slug="rose",
        name="Роза",
        description="",
        price=500,
        photo_file_id="telegram-file-id",
    )

    assert product.photo_file_id == "telegram-file-id"
    session.add.assert_called_once_with(product)
    session.flush.assert_awaited_once()


async def test_create_product_without_photo_defaults_to_none() -> None:
    session = SimpleNamespace(add=Mock(), flush=AsyncMock())

    product = await create_product(
        session,
        category_id=3,
        slug="vanilla",
        name="Ваниль",
        description="",
        price=500,
    )

    assert product.photo_file_id is None
    session.add.assert_called_once_with(product)
