import io
import logging
import mimetypes
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy import select, update
from typing_extensions import Buffer

from app.database.models import Product
from app.database.session import session_factory

logger = logging.getLogger(__name__)
MAX_PRODUCT_IMAGE_BYTES = 20 * 1024 * 1024


class ProductPhotoError(RuntimeError):
    """Raised when a Telegram product photo cannot be safely cached."""


@dataclass(frozen=True)
class ProductPhoto:
    content: bytes
    content_type: str


@dataclass(frozen=True)
class ProductPhotoBackfillResult:
    found_count: int
    cached_count: int
    pending_count: int


class _LimitedBytesIO(io.BytesIO):
    def write(self, content: Buffer) -> int:
        if self.tell() + memoryview(content).nbytes > MAX_PRODUCT_IMAGE_BYTES:
            raise ProductPhotoError("Product photo exceeds the supported size")
        return super().write(content)


async def download_product_photo(bot: Bot, file_id: str) -> ProductPhoto:
    try:
        telegram_file = await bot.get_file(file_id)
        if not telegram_file.file_path:
            raise ValueError("Telegram returned no file path")
        if telegram_file.file_size is not None and telegram_file.file_size > MAX_PRODUCT_IMAGE_BYTES:
            raise ProductPhotoError("Product photo exceeds the supported size")
        destination = _LimitedBytesIO()
        await bot.download_file(telegram_file.file_path, destination=destination)
        content = destination.getvalue()
        content_type = image_content_type(content, telegram_file.file_path)
        if content_type is None:
            raise ValueError("Telegram returned an unsupported image format")
        return ProductPhoto(content, content_type)
    except ProductPhotoError:
        raise
    except (OSError, TelegramAPIError, ValueError) as error:
        raise ProductPhotoError("Telegram product photo could not be downloaded") from error


def image_content_type(content: bytes, file_path: str) -> str | None:
    signatures = (
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
        (b"BM", "image/bmp"),
    )
    for signature, content_type in signatures:
        if content.startswith(signature):
            return content_type
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"

    guessed_type, _ = mimetypes.guess_type(file_path)
    return guessed_type if guessed_type in {"image/jpeg", "image/png", "image/gif", "image/webp"} else None


async def backfill_legacy_product_photos(bot: Bot) -> ProductPhotoBackfillResult:
    """Copy already-configured Telegram file IDs into durable API-readable assets."""
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(Product.id, Product.photo_file_id).where(
                    Product.photo_file_id.is_not(None), Product.photo_data.is_(None)
                )
            )
        ).tuples().all()

    cached = 0
    for product_id, file_id in rows:
        if file_id is None:
            continue
        try:
            photo = await download_product_photo(bot, file_id)
        except ProductPhotoError as error:
            logger.warning(
                "Could not cache an existing product photo",
                extra={"product_id": product_id, "error_type": type(error.__cause__ or error).__name__},
            )
            continue

        async with session_factory.begin() as session:
            result = await session.execute(
                update(Product)
                .where(
                    Product.id == product_id,
                    Product.photo_file_id == file_id,
                    Product.photo_data.is_(None),
                )
                .values(photo_data=photo.content, photo_content_type=photo.content_type)
                .returning(Product.id)
            )
            if result.scalar_one_or_none() is not None:
                cached += 1
    if rows:
        logger.info(
            "Finished backfilling legacy product photos",
            extra={"found_count": len(rows), "cached_count": cached},
        )
    return ProductPhotoBackfillResult(
        found_count=len(rows),
        cached_count=cached,
        pending_count=max(0, len(rows) - cached),
    )
