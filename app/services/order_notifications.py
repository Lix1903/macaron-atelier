import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramNetworkError,
    TelegramNotFound,
    TelegramRetryAfter,
    TelegramServerError,
    TelegramUnauthorizedError,
)
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import OrderNotification
from app.database.session import session_factory
from app.services.notifications import NotificationConfigurationError, send_admin_message

logger = logging.getLogger(__name__)

PENDING = "pending"
PROCESSING = "processing"
DEAD_LETTER = "dead_letter"

RETRY_BASE_SECONDS = 5
RETRY_MAX_SECONDS = 300
MAX_TRANSIENT_ATTEMPTS = 8
MAX_PERMANENT_ATTEMPTS = 3
LEASE_SECONDS = 90
POLL_INTERVAL_SECONDS = 5
BATCH_SIZE = 20


def log_notification_configuration(admin_chat_id: int | None) -> None:
    if admin_chat_id is None or admin_chat_id == 0:
        logger.error(
            "Order notifications are misconfigured: ADMIN_CHAT_ID is missing or invalid; "
            "delivery records will be retained"
        )

SessionFactory = Callable[[], AsyncSession]


@dataclass(frozen=True)
class ClaimedNotification:
    id: int
    claim_token: str
    message: str
    attempt_count: int
    attempts_since_redrive: int


@dataclass(frozen=True)
class ClaimOutcome:
    claim: ClaimedNotification | None
    did_work: bool


@dataclass(frozen=True)
class DeadLetterSummary:
    id: int
    attempt_count: int
    redrive_count: int
    last_error: str | None
    last_error_kind: str | None
    created_at: datetime
    dead_lettered_at: datetime | None


async def deliver_order_notification(
    bot: Bot,
    notification_id: int,
    *,
    make_session: SessionFactory = session_factory,
) -> bool:
    """Claim and deliver one due notification without holding a DB transaction over Telegram I/O."""
    outcome = await _claim_notification(notification_id, make_session=make_session)
    if outcome.claim is None:
        return False
    return await _deliver_claimed_notification(bot, outcome.claim, make_session=make_session)


async def deliver_next_due_order_notification(
    bot: Bot,
    *,
    make_session: SessionFactory = session_factory,
) -> bool:
    """Deliver one due outbox item; return whether the worker made progress."""
    outcome = await _claim_notification(make_session=make_session)
    if outcome.claim is None:
        return outcome.did_work
    await _deliver_claimed_notification(bot, outcome.claim, make_session=make_session)
    return True


async def _claim_notification(
    notification_id: int | None = None,
    *,
    make_session: SessionFactory = session_factory,
) -> ClaimOutcome:
    async with make_session() as session:
        now = await _database_now(session)
        eligible = or_(
            and_(OrderNotification.status == PENDING, OrderNotification.next_attempt_at <= now),
            and_(OrderNotification.status == PROCESSING, OrderNotification.lease_expires_at <= now),
        )
        statement = select(OrderNotification).where(eligible)
        if notification_id is not None:
            statement = statement.where(OrderNotification.id == notification_id)
        notification = await session.scalar(
            statement.order_by(OrderNotification.id).limit(1).with_for_update(skip_locked=True)
        )
        if notification is None:
            return ClaimOutcome(claim=None, did_work=False)

        attempts_since_redrive = notification.attempt_count - notification.attempt_count_at_last_redrive
        max_attempts = _max_attempts(notification.last_error_kind)
        if attempts_since_redrive >= max_attempts:
            notification_id = notification.id
            attempt_count = notification.attempt_count
            notification.status = DEAD_LETTER
            notification.claim_token = None
            notification.lease_expires_at = None
            notification.dead_lettered_at = now
            notification.last_error = notification.last_error or "RetryLimitExceeded"
            notification.last_error_kind = notification.last_error_kind or "retry_exhausted"
            await session.commit()
            logger.error(
                "Order notification moved to dead letter after an exhausted delivery cycle",
                extra={"notification_id": notification_id, "attempt_count": attempt_count},
            )
            return ClaimOutcome(claim=None, did_work=True)

        claim_token = str(uuid4())
        notification.status = PROCESSING
        notification.claim_token = claim_token
        notification.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        notification.attempt_count += 1
        claim = ClaimedNotification(
            id=notification.id,
            claim_token=claim_token,
            message=notification.message,
            attempt_count=notification.attempt_count,
            attempts_since_redrive=attempts_since_redrive + 1,
        )
        await session.commit()
        return ClaimOutcome(claim=claim, did_work=True)


async def _deliver_claimed_notification(
    bot: Bot,
    claim: ClaimedNotification,
    *,
    make_session: SessionFactory,
) -> bool:
    try:
        sent = await send_admin_message(bot, claim.message)
        if not sent:
            raise NotificationConfigurationError("Administrator notification was not delivered")
    except asyncio.CancelledError:
        # The committed lease expires and another worker can reclaim the row.
        raise
    except Exception as error:  # noqa: BLE001 - keep the outbox record for every delivery error.
        await _record_delivery_failure(claim, error, make_session=make_session)
        return False

    return await _remove_delivered_notification(claim, make_session=make_session)


async def _remove_delivered_notification(
    claim: ClaimedNotification,
    *,
    make_session: SessionFactory,
) -> bool:
    async with make_session() as session:
        result = await session.execute(
            delete(OrderNotification)
            .where(
                OrderNotification.id == claim.id,
                OrderNotification.status == PROCESSING,
                OrderNotification.claim_token == claim.claim_token,
            )
            .returning(OrderNotification.id)
        )
        removed = result.scalar_one_or_none() == claim.id
        await session.commit()

    if removed:
        logger.info("Order notification delivered", extra={"notification_id": claim.id})
    else:
        logger.warning(
            "Order notification delivery completed after its lease was replaced",
            extra={"notification_id": claim.id, "attempt_count": claim.attempt_count},
        )
    return removed


async def _record_delivery_failure(
    claim: ClaimedNotification,
    error: Exception,
    *,
    make_session: SessionFactory,
) -> None:
    error_kind = _error_kind(error)
    max_attempts = _max_attempts(error_kind)
    dead_lettered = claim.attempts_since_redrive >= max_attempts
    now: datetime
    async with make_session() as session:
        now = await _database_now(session)
        values: dict[str, object] = {
            "status": DEAD_LETTER if dead_lettered else PENDING,
            "claim_token": None,
            "lease_expires_at": None,
            "last_error": type(error).__name__[:64],
            "last_error_kind": error_kind,
            "dead_lettered_at": now if dead_lettered else None,
        }
        if not dead_lettered:
            delay = _retry_delay(claim.attempts_since_redrive, error)
            values["next_attempt_at"] = now + timedelta(seconds=delay)
        result = await session.execute(
            update(OrderNotification)
            .where(
                OrderNotification.id == claim.id,
                OrderNotification.status == PROCESSING,
                OrderNotification.claim_token == claim.claim_token,
            )
            .values(**values)
            .returning(OrderNotification.id)
        )
        updated = result.scalar_one_or_none() == claim.id
        await session.commit()

    if not updated:
        logger.warning(
            "Ignored delivery failure from an expired order notification lease",
            extra={"notification_id": claim.id, "error_type": type(error).__name__},
        )
        return

    if dead_lettered:
        logger.error(
            "Order notification moved to dead letter",
            extra={
                "notification_id": claim.id,
                "attempt_count": claim.attempt_count,
                "error_type": type(error).__name__,
                "failure_kind": error_kind,
            },
        )
    else:
        logger.warning(
            "Order notification delivery failed; retry scheduled",
            extra={
                "notification_id": claim.id,
                "attempt_count": claim.attempt_count,
                "error_type": type(error).__name__,
                "failure_kind": error_kind,
            },
        )


def _error_kind(error: Exception) -> str:
    if isinstance(error, NotificationConfigurationError):
        return "configuration"
    if isinstance(
        error,
        (
            TelegramBadRequest,
            TelegramForbiddenError,
            TelegramMigrateToChat,
            TelegramNotFound,
            TelegramUnauthorizedError,
        ),
    ):
        return "permanent"
    if isinstance(error, (TelegramNetworkError, TelegramRetryAfter, TelegramServerError, TimeoutError)):
        return "transient"
    # Unclassified failures are retried conservatively rather than discarded.
    return "unknown_retryable"


def _max_attempts(error_kind: str | None) -> int:
    if error_kind in {"configuration", "permanent"}:
        return MAX_PERMANENT_ATTEMPTS
    return MAX_TRANSIENT_ATTEMPTS


def _retry_delay(attempt: int, error: Exception) -> int:
    delay = min(RETRY_BASE_SECONDS * (2 ** min(attempt - 1, 6)), RETRY_MAX_SECONDS)
    if isinstance(error, TelegramRetryAfter):
        delay = max(delay, error.retry_after)
    return delay


async def _database_now(session: AsyncSession) -> datetime:
    value = await session.scalar(select(func.now()))
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    raise RuntimeError("Database did not return a timestamp for outbox processing")


async def list_dead_letter_notifications(
    *,
    make_session: SessionFactory = session_factory,
) -> list[DeadLetterSummary]:
    async with make_session() as session:
        result = await session.execute(
            select(OrderNotification)
            .where(OrderNotification.status == DEAD_LETTER)
            .order_by(OrderNotification.dead_lettered_at, OrderNotification.id)
        )
        rows = result.scalars().all()
        return [
            DeadLetterSummary(
                id=row.id,
                attempt_count=row.attempt_count,
                redrive_count=row.redrive_count,
                last_error=row.last_error,
                last_error_kind=row.last_error_kind,
                created_at=row.created_at,
                dead_lettered_at=row.dead_lettered_at,
            )
            for row in rows
        ]


async def redrive_dead_letter_notification(
    notification_id: int,
    *,
    make_session: SessionFactory = session_factory,
) -> bool:
    """Requeue one dead-letter record for manual delivery; keep lifetime attempt history."""
    async with make_session() as session:
        notification = await session.scalar(
            select(OrderNotification)
            .where(OrderNotification.id == notification_id, OrderNotification.status == DEAD_LETTER)
            .with_for_update(skip_locked=True)
        )
        if notification is None:
            return False
        now = await _database_now(session)
        attempt_count = notification.attempt_count
        redrive_count = notification.redrive_count + 1
        notification.status = PENDING
        notification.next_attempt_at = now
        notification.attempt_count_at_last_redrive = notification.attempt_count
        notification.redrive_count = redrive_count
        notification.dead_lettered_at = None
        notification.claim_token = None
        notification.lease_expires_at = None
        await session.commit()
    logger.warning(
        "Dead-letter order notification manually queued for redelivery",
        extra={
            "notification_id": notification_id,
            "attempt_count": attempt_count,
            "redrive_count": redrive_count,
        },
    )
    return True


async def count_dead_letter_notifications(*, make_session: SessionFactory = session_factory) -> int:
    async with make_session() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(OrderNotification)
                .where(OrderNotification.status == DEAD_LETTER)
            )
            or 0
        )


async def run_order_notification_worker(bot: Bot) -> None:
    """Poll PostgreSQL; committed leases recover automatically after worker restarts."""
    while True:
        try:
            for _ in range(BATCH_SIZE):
                if not await deliver_next_due_order_notification(bot):
                    break
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - keep the background worker alive.
            logger.warning(
                "Order notification worker iteration failed",
                extra={"error_type": type(error).__name__},
            )
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
