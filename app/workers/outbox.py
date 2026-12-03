import asyncio
import logging
import signal
from contextlib import suppress

from aiogram import Bot

from app.config import get_settings
from app.database.session import dispose_database
from app.services.order_notifications import (
    count_dead_letter_notifications,
    log_notification_configuration,
    run_order_notification_worker,
)
from app.services.product_images import backfill_legacy_product_photos

logger = logging.getLogger(__name__)
PHOTO_BACKFILL_INITIAL_RETRY_SECONDS = 60
PHOTO_BACKFILL_MAX_RETRY_SECONDS = 6 * 60 * 60


async def _backfill_legacy_product_photos_until_complete(bot: Bot) -> None:
    retry_delay = PHOTO_BACKFILL_INITIAL_RETRY_SECONDS
    while True:
        try:
            result = await backfill_legacy_product_photos(bot)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - retry cache failures without stopping order delivery.
            logger.warning(
                "Could not backfill legacy product photos; retry scheduled",
                extra={"error_type": type(error).__name__, "retry_seconds": retry_delay},
            )
            pending_count = 1
        else:
            pending_count = result.pending_count
            if result.found_count:
                logger.info(
                    "Legacy product photo cache pass finished",
                    extra={
                        "found_count": result.found_count,
                        "cached_count": result.cached_count,
                        "pending_count": pending_count,
                    },
                )

        if pending_count == 0:
            return
        await asyncio.sleep(retry_delay)
        retry_delay = min(retry_delay * 2, PHOTO_BACKFILL_MAX_RETRY_SECONDS)


async def _run() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    log_notification_configuration(settings.admin_chat_id)
    try:
        dead_letter_count = await count_dead_letter_notifications()
        if dead_letter_count:
            logger.error(
                "Dead-letter order notifications need operator attention",
                extra={"dead_letter_count": dead_letter_count},
            )
    except Exception as error:  # noqa: BLE001 - diagnostics must not prevent delivery attempts.
        logger.warning(
            "Could not inspect dead-letter order notifications at startup",
            extra={"error_type": type(error).__name__},
        )

    bot = Bot(token=settings.bot_token.get_secret_value())
    loop = asyncio.get_running_loop()
    worker_task = asyncio.create_task(run_order_notification_worker(bot), name="order-notification-poller")
    photo_backfill_task = asyncio.create_task(
        _backfill_legacy_product_photos_until_complete(bot),
        name="legacy-product-photo-backfill",
    )
    installed_signals: list[signal.Signals] = []

    def request_shutdown() -> None:
        logger.info("Order notification worker is stopping")
        worker_task.cancel()
        photo_backfill_task.cancel()

    for stop_signal in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(stop_signal, request_shutdown)
        except (NotImplementedError, RuntimeError):
            continue
        installed_signals.append(stop_signal)

    try:
        await worker_task
    except asyncio.CancelledError:
        logger.info("Order notification worker stopped")
    finally:
        for stop_signal in installed_signals:
            with suppress(NotImplementedError, RuntimeError):
                loop.remove_signal_handler(stop_signal)
        worker_task.cancel()
        photo_backfill_task.cancel()
        await asyncio.gather(worker_task, photo_backfill_task, return_exceptions=True)
        await bot.session.close()
        await dispose_database()


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
