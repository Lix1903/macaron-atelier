from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramServerError
from aiogram.methods import SendMessage
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from app.database.base import Base
from app.database.models import Order, OrderNotification, User
from app.services import notifications, order_notifications
from app.services.notifications import NotificationConfigurationError


class SyncSessionAdapter:
    def __init__(self, session: Session) -> None:
        self.session = session

    async def scalar(self, statement: object) -> object | None:
        return self.session.scalar(statement)

    async def execute(self, statement: object) -> object:
        return self.session.execute(statement)

    async def commit(self) -> None:
        self.session.commit()


class SyncSessionContext:
    def __init__(self, engine: object) -> None:
        self.session = Session(engine, expire_on_commit=False)

    async def __aenter__(self) -> SyncSessionAdapter:
        return SyncSessionAdapter(self.session)

    async def __aexit__(self, *_exc: object) -> None:
        self.session.close()


@pytest.fixture
def notification_db() -> Iterator[tuple[Session, object, int, str]]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    user = User(telegram_id=101, first_name="Ася")
    session.add(user)
    session.flush()
    order = Order(
        user_id=user.id,
        status="new",
        customer_name="Ася",
        customer_phone="+7 900 000-00-01",
        delivery_address="Москва",
        total=Decimal("425.50"),
    )
    session.add(order)
    session.flush()
    message = "<b>Заказ №1</b> — customer details stay private"
    notification = OrderNotification(order_id=order.id, message=message)
    session.add(notification)
    session.commit()

    try:
        yield session, engine, notification.id, message
    finally:
        session.close()
        engine.dispose()


def make_session_factory(engine: object):
    return lambda: SyncSessionContext(engine)


def set_notification_due(session: Session, notification_id: int) -> None:
    session.execute(
        update(OrderNotification)
        .where(OrderNotification.id == notification_id)
        .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    session.commit()


@pytest.mark.asyncio
async def test_failed_telegram_send_stays_in_outbox_for_retry(
    notification_db,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, engine, notification_id, message = notification_db
    private_value = "private customer details and bot-token"
    send_message = AsyncMock(side_effect=httpx.ReadTimeout(private_value))
    monkeypatch.setattr(order_notifications, "send_admin_message", send_message)
    bot = object()

    delivered = await order_notifications.deliver_order_notification(
        bot,
        notification_id,
        make_session=make_session_factory(engine),
    )

    session.expire_all()
    saved = session.scalar(select(OrderNotification).where(OrderNotification.id == notification_id))
    assert delivered is False
    assert saved is not None
    assert saved.message == message
    assert saved.status == order_notifications.PENDING
    assert saved.attempt_count == 1
    assert saved.last_error == "ReadTimeout"
    assert saved.last_error_kind == "unknown_retryable"
    assert saved.lease_expires_at is None
    assert saved.claim_token is None
    assert private_value not in caplog.text
    send_message.assert_awaited_once_with(bot, message)


@pytest.mark.asyncio
async def test_successful_telegram_send_removes_outbox_entry(
    notification_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, engine, notification_id, message = notification_db
    bot = object()
    send_message = AsyncMock(return_value=True)
    monkeypatch.setattr(order_notifications, "send_admin_message", send_message)

    delivered = await order_notifications.deliver_order_notification(
        bot,
        notification_id,
        make_session=make_session_factory(engine),
    )

    assert delivered is True
    assert session.scalar(select(OrderNotification).where(OrderNotification.id == notification_id)) is None
    send_message.assert_awaited_once_with(bot, message)


@pytest.mark.asyncio
async def test_missing_admin_chat_id_is_preserved_and_eventually_dead_lettered(
    notification_db,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, engine, notification_id, _message = notification_db
    private_value = "bot-token-must-not-appear"
    send_message = AsyncMock(side_effect=NotificationConfigurationError(private_value))
    monkeypatch.setattr(order_notifications, "send_admin_message", send_message)
    make_session = make_session_factory(engine)

    for attempt in range(order_notifications.MAX_PERMANENT_ATTEMPTS):
        if attempt:
            set_notification_due(session, notification_id)
        assert (
            await order_notifications.deliver_order_notification(
                object(), notification_id, make_session=make_session
            )
            is False
        )

    session.expire_all()
    saved = session.scalar(select(OrderNotification).where(OrderNotification.id == notification_id))
    assert saved is not None
    assert saved.status == order_notifications.DEAD_LETTER
    assert saved.attempt_count == order_notifications.MAX_PERMANENT_ATTEMPTS
    assert saved.last_error == "NotificationConfigurationError"
    assert saved.last_error_kind == "configuration"
    assert saved.dead_lettered_at is not None
    assert private_value not in caplog.text
    assert send_message.await_count == order_notifications.MAX_PERMANENT_ATTEMPTS
    assert await order_notifications.count_dead_letter_notifications(make_session=make_session) == 1


@pytest.mark.asyncio
async def test_send_admin_message_rejects_missing_admin_chat_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notifications, "get_settings", lambda: SimpleNamespace(admin_chat_id=None))

    with pytest.raises(NotificationConfigurationError, match="ADMIN_CHAT_ID is missing or invalid"):
        await notifications.send_admin_message(object(), "safe test message")


@pytest.mark.parametrize("admin_chat_id", [None, 0])
def test_startup_diagnoses_missing_or_invalid_admin_chat_without_logging_values(
    admin_chat_id: int | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    order_notifications.log_notification_configuration(admin_chat_id)

    assert "ADMIN_CHAT_ID is missing or invalid" in caplog.text
    assert "123456789" not in caplog.text


def test_startup_does_not_error_when_admin_chat_is_configured(caplog: pytest.LogCaptureFixture) -> None:
    order_notifications.log_notification_configuration(-1001234567890)

    assert "ADMIN_CHAT_ID is missing or invalid" not in caplog.text


@pytest.mark.asyncio
async def test_claim_sets_lease_and_expired_lease_can_be_reclaimed(notification_db) -> None:
    session, engine, notification_id, message = notification_db
    make_session = make_session_factory(engine)

    first = await order_notifications._claim_notification(notification_id, make_session=make_session)

    session.expire_all()
    saved = session.get(OrderNotification, notification_id)
    assert first.claim is not None
    assert first.claim.message == message
    assert saved is not None
    assert saved.status == order_notifications.PROCESSING
    assert saved.claim_token == first.claim.claim_token
    assert saved.lease_expires_at is not None
    assert saved.attempt_count == 1

    session.execute(
        update(OrderNotification)
        .where(OrderNotification.id == notification_id)
        .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    session.commit()
    second = await order_notifications._claim_notification(notification_id, make_session=make_session)

    session.expire_all()
    saved = session.get(OrderNotification, notification_id)
    assert second.claim is not None
    assert second.claim.claim_token != first.claim.claim_token
    assert saved is not None and saved.claim_token == second.claim.claim_token
    assert saved.attempt_count == 2


@pytest.mark.asyncio
async def test_transient_telegram_failure_uses_backoff_and_dead_letter_listing_is_safe(
    notification_db,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, engine, notification_id, _message = notification_db
    monkeypatch.setattr(
        order_notifications,
        "send_admin_message",
        AsyncMock(
            side_effect=TelegramNetworkError(
                SendMessage(chat_id=1, text="safe test"), "network detail must not be stored"
            )
        ),
    )
    make_session = make_session_factory(engine)

    await order_notifications.deliver_order_notification(object(), notification_id, make_session=make_session)

    session.expire_all()
    saved = session.get(OrderNotification, notification_id)
    assert saved is not None
    assert saved.status == order_notifications.PENDING
    assert saved.attempt_count == 1
    assert saved.last_error_kind == "transient"
    assert saved.next_attempt_at is not None
    next_attempt = saved.next_attempt_at
    if next_attempt.tzinfo is None:
        next_attempt = next_attempt.replace(tzinfo=UTC)
    remaining = (next_attempt - datetime.now(UTC)).total_seconds()
    assert 0 < remaining <= order_notifications.RETRY_BASE_SECONDS
    assert await order_notifications.list_dead_letter_notifications(make_session=make_session) == []


@pytest.mark.asyncio
async def test_permanent_telegram_request_error_moves_to_dead_letter_after_limit(
    notification_db,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session, engine, notification_id, _message = notification_db
    private_detail = "private Telegram response detail"
    permanent_error = TelegramBadRequest(SendMessage(chat_id=1, text="safe test"), private_detail)
    monkeypatch.setattr(
        order_notifications,
        "send_admin_message",
        AsyncMock(side_effect=permanent_error),
    )
    make_session = make_session_factory(engine)

    for attempt in range(order_notifications.MAX_PERMANENT_ATTEMPTS):
        if attempt:
            set_notification_due(session, notification_id)
        assert (
            await order_notifications.deliver_order_notification(
                object(), notification_id, make_session=make_session
            )
            is False
        )

    session.expire_all()
    saved = session.get(OrderNotification, notification_id)
    assert saved is not None
    assert saved.status == order_notifications.DEAD_LETTER
    assert saved.attempt_count == order_notifications.MAX_PERMANENT_ATTEMPTS
    assert saved.last_error == "TelegramBadRequest"
    assert saved.last_error_kind == "permanent"
    assert private_detail not in caplog.text
    assert (
        order_notifications._error_kind(
            TelegramServerError(SendMessage(chat_id=1, text="safe test"), "temporary server failure")
        )
        == "transient"
    )


@pytest.mark.asyncio
async def test_manual_redrive_preserves_lifetime_attempts(notification_db) -> None:
    session, engine, notification_id, _message = notification_db
    session.execute(
        update(OrderNotification)
        .where(OrderNotification.id == notification_id)
        .values(
            status=order_notifications.DEAD_LETTER,
            attempt_count=order_notifications.MAX_PERMANENT_ATTEMPTS,
            dead_lettered_at=datetime.now(UTC),
            last_error="TelegramBadRequest",
            last_error_kind="permanent",
        )
    )
    session.commit()
    make_session = make_session_factory(engine)

    redriven = await order_notifications.redrive_dead_letter_notification(
        notification_id, make_session=make_session
    )

    session.expire_all()
    saved = session.get(OrderNotification, notification_id)
    assert redriven is True
    assert saved is not None
    assert saved.status == order_notifications.PENDING
    assert saved.attempt_count == order_notifications.MAX_PERMANENT_ATTEMPTS
    assert saved.attempt_count_at_last_redrive == order_notifications.MAX_PERMANENT_ATTEMPTS
    assert saved.redrive_count == 1
    assert saved.last_error == "TelegramBadRequest"
    assert saved.dead_lettered_at is None
    assert (
        await order_notifications.redrive_dead_letter_notification(notification_id, make_session=make_session)
        is False
    )
