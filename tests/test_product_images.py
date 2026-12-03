from __future__ import annotations

from types import SimpleNamespace
from typing import Self

import pytest
from sqlalchemy.sql.selectable import Select

from app.services import product_images
from app.services.product_images import MAX_PRODUCT_IMAGE_BYTES, ProductPhotoBackfillResult, ProductPhotoError
from app.workers import outbox


class FakeBot:
    def __init__(self, *, file_size: int | None = None) -> None:
        self.telegram_file = SimpleNamespace(file_path="photos/item.jpg", file_size=file_size)
        self.download_count = 0

    async def get_file(self, _file_id: str) -> SimpleNamespace:
        return self.telegram_file

    async def download_file(self, _file_path: str, *, destination) -> object:
        self.download_count += 1
        destination.write(b"\xff\xd8\xffcached-product-photo")
        return destination


class _Result:
    def __init__(self, rows=(), rowcount: int = 0) -> None:
        self.rows = rows
        self.rowcount = rowcount

    def tuples(self) -> _Result:
        return self

    def all(self) -> list[tuple[int, str]]:
        return self.rows

    def scalar_one_or_none(self) -> int | None:
        return 42 if self.rowcount else None


class _AsyncSession:
    def __init__(self, factory: _SessionFactory) -> None:
        self.factory = factory

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def execute(self, statement: object) -> _Result:
        if isinstance(statement, Select):
            return _Result(self.factory.rows)
        self.factory.updates.append(statement)
        return _Result(rowcount=1)


class _SessionFactory:
    def __init__(self, rows: list[tuple[int, str]]) -> None:
        self.rows = rows
        self.updates: list[object] = []

    def __call__(self) -> _AsyncSession:
        return _AsyncSession(self)

    def begin(self) -> _AsyncSession:
        return _AsyncSession(self)


@pytest.mark.asyncio
async def test_telegram_photo_download_checks_type_and_size() -> None:
    bot = FakeBot()

    photo = await product_images.download_product_photo(bot, "telegram-file-id")

    assert photo.content == b"\xff\xd8\xffcached-product-photo"
    assert photo.content_type == "image/jpeg"
    assert bot.download_count == 1

    oversized_bot = FakeBot(file_size=MAX_PRODUCT_IMAGE_BYTES + 1)
    with pytest.raises(ProductPhotoError, match="supported size"):
        await product_images.download_product_photo(oversized_bot, "telegram-file-id")
    assert oversized_bot.download_count == 0


@pytest.mark.asyncio
async def test_legacy_telegram_photos_are_backfilled_to_database_assets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions = _SessionFactory([(42, "legacy-telegram-file-id")])
    monkeypatch.setattr(product_images, "session_factory", sessions)

    result = await product_images.backfill_legacy_product_photos(FakeBot())

    assert result == ProductPhotoBackfillResult(found_count=1, cached_count=1, pending_count=0)
    assert len(sessions.updates) == 1
    statement = str(sessions.updates[0])
    assert "photo_data" in statement
    assert "photo_content_type" in statement


@pytest.mark.asyncio
async def test_failed_legacy_photo_download_stays_pending_for_worker_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UnavailableBot(FakeBot):
        async def get_file(self, _file_id: str) -> SimpleNamespace:
            raise OSError("temporary Telegram outage")

    sessions = _SessionFactory([(42, "legacy-telegram-file-id")])
    monkeypatch.setattr(product_images, "session_factory", sessions)

    result = await product_images.backfill_legacy_product_photos(UnavailableBot())

    assert result == ProductPhotoBackfillResult(found_count=1, cached_count=0, pending_count=1)
    assert sessions.updates == []


@pytest.mark.asyncio
async def test_worker_retries_legacy_photo_backfill_with_a_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    results = [
        ProductPhotoBackfillResult(found_count=1, cached_count=0, pending_count=1),
        ProductPhotoBackfillResult(found_count=1, cached_count=1, pending_count=0),
    ]
    retry_delays: list[int] = []

    async def backfill(_bot: object) -> ProductPhotoBackfillResult:
        return results.pop(0)

    async def sleep(delay: int) -> None:
        retry_delays.append(delay)

    monkeypatch.setattr(outbox, "backfill_legacy_product_photos", backfill)
    monkeypatch.setattr(outbox.asyncio, "sleep", sleep)

    await outbox._backfill_legacy_product_photos_until_complete(object())

    assert retry_delays == [outbox.PHOTO_BACKFILL_INITIAL_RETRY_SECONDS]
