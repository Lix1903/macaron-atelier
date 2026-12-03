import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

CACHE_TTL_SECONDS = 15 * 60
CACHE_MAX_ENTRIES = 64
CACHE_MAX_BYTES = 64 * 1024 * 1024
CACHE_MAX_ITEM_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class CachedImage:
    content: bytes
    content_type: str


@dataclass(frozen=True, slots=True)
class _CacheEntry:
    image: CachedImage
    expires_at: float


class ProductImageCache:
    """Bounded process-local TTL cache with request coalescing for Telegram photos."""

    def __init__(
        self,
        *,
        ttl_seconds: int = CACHE_TTL_SECONDS,
        max_entries: int = CACHE_MAX_ENTRIES,
        max_bytes: int = CACHE_MAX_BYTES,
        max_item_bytes: int = CACHE_MAX_ITEM_BYTES,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._max_item_bytes = max_item_bytes
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._inflight: dict[str, asyncio.Task[CachedImage]] = {}
        self._size_bytes = 0
        self._lock = asyncio.Lock()

    async def get_or_load(
        self,
        file_id: str,
        loader: Callable[[], Awaitable[CachedImage]],
    ) -> CachedImage:
        async with self._lock:
            now = time.monotonic()
            entry = self._entries.get(file_id)
            if entry is not None and entry.expires_at > now:
                self._entries.move_to_end(file_id)
                return entry.image
            if entry is not None:
                self._remove(file_id)

            task = self._inflight.get(file_id)
            if task is None:
                task = asyncio.create_task(self._load_and_cache(file_id, loader))
                task.add_done_callback(_consume_task_exception)
                self._inflight[file_id] = task

        return await asyncio.shield(task)

    async def _load_and_cache(
        self,
        file_id: str,
        loader: Callable[[], Awaitable[CachedImage]],
    ) -> CachedImage:
        try:
            image = await loader()
        except BaseException:
            async with self._lock:
                self._inflight.pop(file_id, None)
            raise

        async with self._lock:
            if len(image.content) <= self._max_item_bytes:
                self._purge_expired(time.monotonic())
                existing = self._entries.pop(file_id, None)
                if existing is not None:
                    self._size_bytes -= len(existing.image.content)
                while self._entries and (
                    len(self._entries) >= self._max_entries
                    or self._size_bytes + len(image.content) > self._max_bytes
                ):
                    oldest_key, oldest_entry = self._entries.popitem(last=False)
                    self._size_bytes -= len(oldest_entry.image.content)
                    if oldest_key == file_id:
                        continue
                if len(image.content) <= self._max_bytes:
                    self._entries[file_id] = _CacheEntry(
                        image=image,
                        expires_at=time.monotonic() + self._ttl_seconds,
                    )
                    self._size_bytes += len(image.content)
            self._inflight.pop(file_id, None)
        return image

    def _purge_expired(self, now: float) -> None:
        expired_keys = [
            key for key, entry in self._entries.items() if entry.expires_at <= now
        ]
        for key in expired_keys:
            self._remove(key)

    def _remove(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._size_bytes -= len(entry.image.content)


def _consume_task_exception(task: asyncio.Task[CachedImage]) -> None:
    if not task.cancelled():
        task.exception()


product_image_cache = ProductImageCache()
