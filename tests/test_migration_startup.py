import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).parents[1]


def _photo_asset_migration():
    path = PROJECT_ROOT / "alembic" / "versions" / "20261109_01_add_product_photo_assets.py"
    spec = importlib.util.spec_from_file_location(f"photo_asset_migration_{uuid4().hex}", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_compose_runs_migrations_once_before_api_bot_and_worker() -> None:
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text()
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text()
    alembic_env = (PROJECT_ROOT / "alembic" / "env.py").read_text()

    assert "  migrate:\n" in compose
    assert 'command: ["alembic", "upgrade", "head"]' in compose
    assert 'command: ["uvicorn", "app.api.main:app"' in compose
    assert 'command: ["python", "-m", "app.main"]' in compose
    assert 'command: ["python", "-m", "app.workers.outbox"]' in compose
    assert compose.count("condition: service_completed_successfully") == 3
    assert "DATABASE_URL: postgresql+asyncpg://" in compose
    assert "@postgres:5432/" in compose
    assert "127.0.0.1:5432:5432" in compose
    assert "127.0.0.1:8000:8000" in compose
    assert "external: true" not in compose
    assert "macaron_telegram" not in compose
    assert "TELEGRAM_VPN_DOCKER_NETWORK" not in compose
    assert "gw_priority" not in compose
    assert "get_database_settings().database_url" in alembic_env
    assert "alembic upgrade head" not in dockerfile

def test_database_settings_for_migrations_do_not_require_bot_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import DatabaseSettings

    database_url = "postgresql+asyncpg://migration_test:placeholder@localhost:5432/migration_test"
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.delenv("BOT_TOKEN", raising=False)

    settings = DatabaseSettings(_env_file=None)

    assert settings.database_url == database_url


@pytest.mark.asyncio
async def test_api_lifespan_does_not_start_telegram_polling_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock

    import app.api.main as api_main

    dispose_database = AsyncMock()
    monkeypatch.setattr(api_main, "dispose_database", dispose_database)
    application = api_main.create_app()

    async with application.router.lifespan_context(application):
        assert not hasattr(application.state, "notification_worker")
        assert not hasattr(application.state, "telegram_bot")

    dispose_database.assert_awaited_once()


def test_product_photo_migration_adds_nullable_columns_and_downgrades_when_empty() -> None:
    migration = _photo_asset_migration()
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY, photo_file_id TEXT)"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
            column_names = {column["name"] for column in inspect(connection).get_columns("products")}
            assert {"photo_data", "photo_content_type"} <= column_names

        with engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
            column_names = {column["name"] for column in inspect(connection).get_columns("products")}
            assert "photo_data" not in column_names
            assert "photo_content_type" not in column_names
    finally:
        engine.dispose()


def test_product_photo_migration_refuses_to_drop_saved_assets() -> None:
    migration = _photo_asset_migration()
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY, photo_file_id TEXT)"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
            connection.execute(
                text("INSERT INTO products (id, photo_file_id, photo_data, photo_content_type) "
                     "VALUES (1, 'telegram-file-id', X'FFD8FF', 'image/jpeg')")
            )

        with (
            engine.begin() as connection, pytest.raises(RuntimeError, match="cached photo assets"),
            Operations.context(MigrationContext.configure(connection)),
        ):
            migration.downgrade()

        with engine.connect() as connection:
            column_names = {column["name"] for column in inspect(connection).get_columns("products")}
            assert {"photo_data", "photo_content_type"} <= column_names
            assert connection.execute(text("SELECT photo_data FROM products WHERE id = 1")).scalar_one()
    finally:
        engine.dispose()
