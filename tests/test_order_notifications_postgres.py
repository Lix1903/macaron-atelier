import asyncio
import importlib.util
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import SendMessage
from alembic.migration import MigrationContext
from alembic.operations import Operations
from dotenv import dotenv_values
from sqlalchemy import func, inspect, select, text, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.dependencies import get_db_session
from app.api.main import app
from app.api.session_store import create_api_session, revoke_api_session
from app.database.base import Base
from app.database.models import (
    Cart,
    CartItem,
    Category,
    Order,
    OrderItem,
    OrderNotification,
    Product,
    User,
)
from app.services import order_notifications

PROJECT_ROOT = Path(__file__).parents[1]
TEST_DATABASE_REQUIRED_MESSAGE = (
    "Set TEST_POSTGRES_URL to a dedicated loopback or CI-service PostgreSQL test database that differs "
    "from the configured DATABASE_URL; no URL values or credentials are shown."
)


def _database_identity(url: URL) -> tuple[str, int, str | None]:
    host = (url.host or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"}:
        host = "loopback"
    return host, url.port or 5432, url.database


def _local_async_url(raw_url: str) -> URL:
    try:
        url = make_url(raw_url)
    except ArgumentError:
        pytest.fail("TEST_POSTGRES_URL is not a valid PostgreSQL URL; credentials are omitted.")
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+asyncpg")
    if url.drivername != "postgresql+asyncpg":
        pytest.fail("TEST_POSTGRES_URL must use PostgreSQL with asyncpg; credentials are omitted.")
    is_loopback = url.host in {"localhost", "127.0.0.1", "::1"}
    is_ci_service = url.host == "postgres" and url.username == "outbox_ci_test" and url.port in {None, 5432}
    if not is_loopback and not is_ci_service:
        pytest.fail(
            "TEST_POSTGRES_URL must use loopback or the dedicated PostgreSQL CI service; "
            "credentials are omitted."
        )
    if not url.database or "test" not in url.database.lower():
        pytest.fail("TEST_POSTGRES_URL must name a dedicated test database; credentials are omitted.")

    working_urls: list[str] = []
    environment_url = os.environ.get("DATABASE_URL")
    if environment_url:
        working_urls.append(environment_url)
    env_file = PROJECT_ROOT / ".env"
    if env_file.is_file():
        try:
            dotenv_url = dotenv_values(env_file).get("DATABASE_URL")
        except (OSError, UnicodeError):
            pytest.fail("Could not inspect configured DATABASE_URL safely; refusing database cleanup.")
        if dotenv_url:
            working_urls.append(dotenv_url)
    if not working_urls:
        pytest.fail("Could not determine the configured DATABASE_URL; refusing database cleanup.")

    try:
        test_identity = _database_identity(url)
        working_identities = [_database_identity(make_url(value)) for value in working_urls]
    except ArgumentError:
        pytest.fail("Could not compare database identities safely; refusing database cleanup.")
    if test_identity in working_identities:
        pytest.fail("TEST_POSTGRES_URL matches configured DATABASE_URL; refusing database cleanup.")
    return url


def test_postgres_test_url_guard_rejects_working_database_without_echoing_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unsafe_url = "postgresql+asyncpg://sensitive_user:sensitive_password@localhost:55432/outbox_test_db"
    monkeypatch.setenv("DATABASE_URL", unsafe_url)

    with pytest.raises(pytest.fail.Exception) as failure:
        _local_async_url(unsafe_url)

    assert "sensitive_user" not in str(failure.value)
    assert "sensitive_password" not in str(failure.value)


def _load_migration(revision: str) -> ModuleType:
    migration_path = PROJECT_ROOT / "alembic" / "versions" / f"{revision}.py"
    spec = importlib.util.spec_from_file_location(f"migration_{revision}_{uuid4().hex}", migration_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration {revision}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_migration(connection: object, migration: ModuleType, action: str) -> None:
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        getattr(migration, action)()


@pytest.fixture
async def postgres_notification_db() -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], int]]:
    raw_url = os.environ.get("TEST_POSTGRES_URL")
    if not raw_url:
        pytest.skip("TEST_POSTGRES_URL is not configured; PostgreSQL integration test was not run.")

    url = _local_async_url(raw_url)
    schema = f"outbox_test_{uuid4().hex}"
    admin_engine = create_async_engine(url)
    test_engine = None
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))

        test_engine = create_async_engine(
            url,
            connect_args={"server_settings": {"search_path": schema}},
        )
        async with test_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        make_session = async_sessionmaker(test_engine, expire_on_commit=False)
        async with make_session() as session:
            user = User(telegram_id=uuid4().int % (2**62), first_name="Тест")
            session.add(user)
            await session.flush()
            order = Order(
                user_id=user.id,
                status="new",
                customer_name="Тест",
                customer_phone="+7 900 000-00-00",
                delivery_address="Москва",
                total=Decimal("100.00"),
            )
            session.add(order)
            await session.flush()
            notification = OrderNotification(order_id=order.id, message="test message")
            session.add(notification)
            await session.commit()
            notification_id = notification.id

        yield make_session, notification_id
    finally:
        if test_engine is not None:
            await test_engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin_engine.dispose()


@pytest.fixture
async def postgres_migration_engine() -> AsyncIterator[object]:
    raw_url = os.environ.get("TEST_POSTGRES_URL")
    if not raw_url:
        pytest.skip("TEST_POSTGRES_URL is not configured; PostgreSQL integration test was not run.")

    url = _local_async_url(raw_url)
    schema = f"outbox_migration_test_{uuid4().hex}"
    admin_engine = create_async_engine(url)
    test_engine = None
    migration01 = _load_migration("20261106_01_add_order_notification_outbox")
    migration02 = _load_migration("20261106_02_add_notification_leases_and_dead_letters")
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        test_engine = create_async_engine(
            url,
            connect_args={"server_settings": {"search_path": schema}},
        )
        async with test_engine.begin() as connection:
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=[User.__table__, Order.__table__],
                )
            )
            await connection.run_sync(
                lambda sync_connection: _run_migration(sync_connection, migration01, "upgrade")
            )
            await connection.run_sync(
                lambda sync_connection: _run_migration(sync_connection, migration02, "upgrade")
            )

        yield test_engine
    finally:
        if test_engine is not None:
            await test_engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin_engine.dispose()


@pytest.fixture
async def postgres_checkout_db() -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], int]]:
    raw_url = os.environ.get("TEST_POSTGRES_URL")
    if not raw_url:
        pytest.skip("TEST_POSTGRES_URL is not configured; PostgreSQL integration test was not run.")

    url = _local_async_url(raw_url)
    schema = f"outbox_checkout_test_{uuid4().hex}"
    admin_engine = create_async_engine(url)
    test_engine = None
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        test_engine = create_async_engine(
            url,
            connect_args={"server_settings": {"search_path": schema}},
        )
        async with test_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        make_session = async_sessionmaker(test_engine, expire_on_commit=False)
        async with make_session() as session:
            user = User(telegram_id=uuid4().int % (2**62), first_name="Тест")
            category = Category(name="Печенье", slug="cookies", is_active=True)
            session.add_all([user, category])
            await session.flush()
            product = Product(
                category_id=category.id,
                slug="macaron",
                name="Макарон",
                description="Тестовый товар",
                price=Decimal("425.50"),
                is_available=True,
            )
            cart = Cart(user_id=user.id)
            session.add_all([product, cart])
            await session.flush()
            session.add(CartItem(cart_id=cart.id, product_id=product.id, quantity=2))
            await session.commit()
            user_id = user.id

        yield make_session, user_id
    finally:
        if test_engine is not None:
            await test_engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_claim_is_exclusive_and_releases_row_lock_before_telegram(
    postgres_notification_db,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_session, notification_id = postgres_notification_db
    worker_count = 4
    claim_barrier = asyncio.Barrier(worker_count)
    send_started = asyncio.Event()
    release_send = asyncio.Event()
    send_count = 0
    original_claim = order_notifications._claim_notification

    async def synchronized_claim(*args, **kwargs):
        await claim_barrier.wait()
        return await original_claim(*args, **kwargs)

    async def slow_send(_bot: object, _message: str) -> bool:
        nonlocal send_count
        send_count += 1
        send_started.set()
        await release_send.wait()
        return True

    monkeypatch.setattr(order_notifications, "_claim_notification", synchronized_claim)
    monkeypatch.setattr(order_notifications, "send_admin_message", slow_send)
    workers = [
        asyncio.create_task(
            order_notifications.deliver_order_notification(
                object(), notification_id, make_session=make_session
            )
        )
        for _ in range(worker_count)
    ]

    try:
        await asyncio.wait_for(send_started.wait(), timeout=5)
        await asyncio.sleep(0)
        async with make_session() as session:
            locked_row = await session.scalar(
                select(OrderNotification)
                .where(OrderNotification.id == notification_id)
                .with_for_update(nowait=True)
            )
            assert locked_row is not None
            assert locked_row.status == order_notifications.PROCESSING
            await session.rollback()

        release_send.set()
        results = await asyncio.gather(*workers)
        assert sum(results) == 1
        assert send_count == 1
    finally:
        release_send.set()
        for worker in workers:
            if not worker.done():
                worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


@pytest.mark.asyncio
async def test_postgres_expired_lease_is_reclaimed_after_worker_crash(
    postgres_notification_db,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_session, notification_id = postgres_notification_db
    first_claim = await order_notifications._claim_notification(notification_id, make_session=make_session)
    assert first_claim.claim is not None
    async with make_session() as session:
        saved = await session.get(OrderNotification, notification_id)
        assert saved is not None
        assert saved.claim_token == first_claim.claim.claim_token
        assert saved.lease_expires_at is not None
        assert saved.attempt_count == 1

    async with make_session() as session:
        await session.execute(
            update(OrderNotification)
            .where(OrderNotification.id == notification_id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await session.commit()

    send_message = asyncio.Event()
    recovered_claim_tokens: list[str | None] = []

    async def fail_after_recovery(_bot: object, _message: str) -> bool:
        async with make_session() as session:
            recovered = await session.get(OrderNotification, notification_id)
            assert recovered is not None
            recovered_claim_tokens.append(recovered.claim_token)
        send_message.set()
        raise TimeoutError("simulated worker recovery send failure")

    monkeypatch.setattr(order_notifications, "send_admin_message", fail_after_recovery)
    progressed = await order_notifications.deliver_next_due_order_notification(
        object(), make_session=make_session
    )
    assert progressed is True
    assert send_message.is_set()
    assert len(recovered_claim_tokens) == 1
    assert recovered_claim_tokens[0] is not None
    assert recovered_claim_tokens[0] != first_claim.claim.claim_token

    async with make_session() as session:
        saved = await session.scalar(select(OrderNotification).where(OrderNotification.id == notification_id))
        assert saved is not None
        assert saved.status == order_notifications.PENDING
        assert saved.attempt_count == 2
        assert saved.claim_token is None
        assert saved.lease_expires_at is None


@pytest.mark.asyncio
async def test_postgres_retry_then_success_is_idempotent(
    postgres_notification_db,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_session, notification_id = postgres_notification_db
    network_error = TelegramNetworkError(
        SendMessage(chat_id=1, text="safe test"), "network detail must not be stored"
    )
    send = AsyncMock(side_effect=[network_error, True])
    monkeypatch.setattr(order_notifications, "send_admin_message", send)

    delivered = await order_notifications.deliver_order_notification(
        object(), notification_id, make_session=make_session
    )
    assert delivered is False

    async with make_session() as session:
        saved = await session.get(OrderNotification, notification_id)
        assert saved is not None
        assert saved.status == order_notifications.PENDING
        assert saved.attempt_count == 1
        assert saved.last_error_kind == "transient"
        assert saved.last_error == "TelegramNetworkError"
        assert saved.next_attempt_at is not None
        assert (saved.next_attempt_at - datetime.now(UTC)).total_seconds() > 0

    async with make_session.begin() as session:
        await session.execute(
            update(OrderNotification)
            .where(OrderNotification.id == notification_id)
            .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=1))
        )

    delivered = await order_notifications.deliver_order_notification(
        object(), notification_id, make_session=make_session
    )
    assert delivered is True
    assert send.await_count == 2

    async with make_session() as session:
        assert await session.get(OrderNotification, notification_id) is None
    assert (
        await order_notifications.deliver_order_notification(
            object(), notification_id, make_session=make_session
        )
        is False
    )
    assert send.await_count == 2


@pytest.mark.asyncio
async def test_postgres_dead_letter_redrive_preserves_history_and_rejects_duplicate_redrive(
    postgres_notification_db,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_session, notification_id = postgres_notification_db
    private_detail = "private Telegram response detail"
    permanent_error = TelegramBadRequest(SendMessage(chat_id=1, text="safe test"), private_detail)
    monkeypatch.setattr(order_notifications, "send_admin_message", AsyncMock(side_effect=permanent_error))

    for attempt in range(order_notifications.MAX_PERMANENT_ATTEMPTS):
        if attempt:
            async with make_session.begin() as session:
                await session.execute(
                    update(OrderNotification)
                    .where(OrderNotification.id == notification_id)
                    .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=1))
                )
        assert (
            await order_notifications.deliver_order_notification(
                object(), notification_id, make_session=make_session
            )
            is False
        )

    async with make_session() as session:
        saved = await session.get(OrderNotification, notification_id)
        assert saved is not None
        assert saved.status == order_notifications.DEAD_LETTER
        assert saved.attempt_count == order_notifications.MAX_PERMANENT_ATTEMPTS
        assert saved.last_error_kind == "permanent"
        assert private_detail not in (saved.last_error or "")
        assert len(await order_notifications.list_dead_letter_notifications(make_session=make_session)) == 1

    assert await order_notifications.redrive_dead_letter_notification(
        notification_id, make_session=make_session
    )
    assert not await order_notifications.redrive_dead_letter_notification(
        notification_id, make_session=make_session
    )

    async with make_session() as session:
        saved = await session.get(OrderNotification, notification_id)
        assert saved is not None
        assert saved.status == order_notifications.PENDING
        assert saved.attempt_count == order_notifications.MAX_PERMANENT_ATTEMPTS
        assert saved.attempt_count_at_last_redrive == order_notifications.MAX_PERMANENT_ATTEMPTS
        assert saved.redrive_count == 1
        assert saved.last_error == "TelegramBadRequest"
        assert saved.dead_lettered_at is None

    successful_send = AsyncMock(return_value=True)
    monkeypatch.setattr(order_notifications, "send_admin_message", successful_send)
    assert await order_notifications.deliver_order_notification(
        object(), notification_id, make_session=make_session
    )
    assert not await order_notifications.deliver_order_notification(
        object(), notification_id, make_session=make_session
    )
    assert successful_send.await_count == 1


@pytest.mark.asyncio
async def test_postgres_empty_outbox_can_be_downgraded_through_both_revisions(
    postgres_migration_engine,
) -> None:
    migration01 = _load_migration("20261106_01_add_order_notification_outbox")
    migration02 = _load_migration("20261106_02_add_notification_leases_and_dead_letters")

    async with postgres_migration_engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: _run_migration(sync_connection, migration02, "downgrade")
        )
        still_exists = await connection.run_sync(
            lambda sync_connection: inspect(sync_connection).has_table("order_notifications")
        )
        assert still_exists
        await connection.run_sync(
            lambda sync_connection: _run_migration(sync_connection, migration01, "downgrade")
        )
        still_exists = await connection.run_sync(
            lambda sync_connection: inspect(sync_connection).has_table("order_notifications")
        )
        assert not still_exists


@pytest.mark.asyncio
async def test_postgres_nonempty_outbox_downgrades_are_blocked_without_losing_state(
    postgres_migration_engine,
) -> None:
    migration01 = _load_migration("20261106_01_add_order_notification_outbox")
    migration02 = _load_migration("20261106_02_add_notification_leases_and_dead_letters")
    make_session = async_sessionmaker(postgres_migration_engine, expire_on_commit=False)
    async with make_session() as session:
        user = User(telegram_id=uuid4().int % (2**62), first_name="Тест")
        session.add(user)
        await session.flush()
        order = Order(
            user_id=user.id,
            status="new",
            customer_name="Тест",
            customer_phone="+7 900 000-00-00",
            delivery_address="Москва",
            total=Decimal("100.00"),
        )
        session.add(order)
        await session.flush()
        notification = OrderNotification(
            order_id=order.id,
            message="dead-letter test",
            status=order_notifications.DEAD_LETTER,
            attempt_count=3,
            attempt_count_at_last_redrive=1,
            redrive_count=1,
            dead_lettered_at=datetime.now(UTC),
            last_error="TelegramBadRequest",
            last_error_kind="permanent",
        )
        session.add(notification)
        await session.commit()
        order_id = order.id
        notification_id = notification.id

    with pytest.raises(RuntimeError, match="Process or safely archive"):
        async with postgres_migration_engine.begin() as connection:
            await connection.run_sync(
                lambda sync_connection: _run_migration(sync_connection, migration02, "downgrade")
            )

    async with make_session() as session:
        saved = await session.scalar(select(OrderNotification).where(OrderNotification.id == notification_id))
        assert saved is not None
        assert (saved.status, saved.claim_token, saved.lease_expires_at) == (
            order_notifications.DEAD_LETTER,
            None,
            None,
        )
        assert (saved.attempt_count, saved.attempt_count_at_last_redrive, saved.redrive_count) == (3, 1, 1)
        assert (saved.last_error, saved.last_error_kind) == ("TelegramBadRequest", "permanent")
        assert saved.dead_lettered_at is not None
        await session.delete(saved)
        await session.commit()

    async with postgres_migration_engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: _run_migration(sync_connection, migration02, "downgrade")
        )
        await connection.execute(
            text("INSERT INTO order_notifications (order_id, message) VALUES (:order_id, :message)"),
            {"order_id": order_id, "message": "base revision test"},
        )

    with pytest.raises(RuntimeError, match="Process or safely archive"):
        async with postgres_migration_engine.begin() as connection:
            await connection.run_sync(
                lambda sync_connection: _run_migration(sync_connection, migration01, "downgrade")
            )

    async with postgres_migration_engine.connect() as connection:
        row_count = await connection.scalar(text("SELECT count(*) FROM order_notifications"))
        assert row_count == 1


@pytest.mark.asyncio
async def test_postgres_product_photo_migration_preserves_rows_and_blocks_asset_loss(
    postgres_migration_engine,
) -> None:
    migration = _load_migration("20261109_01_add_product_photo_assets")

    async with postgres_migration_engine.begin() as connection:
        await connection.execute(
            text(
                "CREATE TABLE products (id INTEGER PRIMARY KEY, photo_file_id TEXT NOT NULL)"
            )
        )
        await connection.execute(
            text("INSERT INTO products (id, photo_file_id) VALUES (1, 'legacy-telegram-file-id')")
        )
        await connection.run_sync(
            lambda sync_connection: _run_migration(sync_connection, migration, "upgrade")
        )
        columns = await connection.run_sync(lambda sync_connection: inspect(sync_connection).get_columns("products"))
        by_name = {column["name"]: column for column in columns}
        assert by_name["photo_data"]["nullable"] is True
        assert by_name["photo_content_type"]["nullable"] is True

        existing = (
            await connection.execute(
                text("SELECT photo_file_id, photo_data, photo_content_type FROM products WHERE id = 1")
            )
        ).one()
        assert existing == ("legacy-telegram-file-id", None, None)

        await connection.run_sync(
            lambda sync_connection: _run_migration(sync_connection, migration, "downgrade")
        )
        columns = await connection.run_sync(lambda sync_connection: inspect(sync_connection).get_columns("products"))
        assert "photo_data" not in {column["name"] for column in columns}

        await connection.run_sync(
            lambda sync_connection: _run_migration(sync_connection, migration, "upgrade")
        )
        await connection.execute(
            text(
                "UPDATE products SET photo_data = :photo_data, photo_content_type = 'image/jpeg' WHERE id = 1"
            ),
            {"photo_data": b"\xff\xd8\xffcached-photo"},
        )
        with pytest.raises(RuntimeError, match="cached photo assets"):
            await connection.run_sync(
                lambda sync_connection: _run_migration(sync_connection, migration, "downgrade")
            )

        columns = await connection.run_sync(lambda sync_connection: inspect(sync_connection).get_columns("products"))
        assert {"photo_data", "photo_content_type"} <= {column["name"] for column in columns}
        saved_photo = await connection.scalar(text("SELECT photo_data FROM products WHERE id = 1"))
        assert saved_photo == b"\xff\xd8\xffcached-photo"


@pytest.mark.asyncio
async def test_postgres_order_transaction_rolls_back_order_items_cart_clear_and_outbox(
    postgres_checkout_db,
) -> None:
    make_session, user_id = postgres_checkout_db
    trigger_suffix = uuid4().hex
    trigger_function = f"fail_outbox_insert_{trigger_suffix}"
    trigger_name = f"fail_outbox_insert_{trigger_suffix}"
    async with make_session() as session:
        await session.execute(
            text(
                f"CREATE FUNCTION {trigger_function}() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION 'test outbox insert failure'; END $$"
            )
        )
        await session.execute(
            text(
                f"CREATE TRIGGER {trigger_name} BEFORE INSERT ON order_notifications "
                f"FOR EACH ROW EXECUTE FUNCTION {trigger_function}()"
            )
        )
        await session.commit()

    token, _ = create_api_session(user_id)
    previous_db_override = app.dependency_overrides.get(get_db_session)

    async def override_db_session() -> AsyncIterator[AsyncSession]:
        async with make_session() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/orders",
                json={
                    "customer_name": "Тест",
                    "customer_phone": "+7 900 000-00-00",
                    "delivery_address": "Москва",
                    "comment": None,
                },
                headers={"Authorization": f"Bearer {token}"},
            )
    finally:
        revoke_api_session(token)
        if previous_db_override is None:
            app.dependency_overrides.pop(get_db_session, None)
        else:
            app.dependency_overrides[get_db_session] = previous_db_override

    assert response.status_code == 500
    async with make_session() as session:
        assert (
            await session.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id)) == 0
        )
        assert await session.scalar(select(func.count()).select_from(OrderItem)) == 0
        assert await session.scalar(select(func.count()).select_from(OrderNotification)) == 0
        assert await session.scalar(select(func.count()).select_from(CartItem)) == 1
