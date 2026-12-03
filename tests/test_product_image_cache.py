import asyncio

import pytest

from app.api.image_cache import CachedImage, ProductImageCache


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_image_load() -> None:
    cache = ProductImageCache()
    loader_started = asyncio.Event()
    allow_loader_to_finish = asyncio.Event()
    load_count = 0
    expected_image = CachedImage(content=b"image-bytes", content_type="image/jpeg")

    async def loader() -> CachedImage:
        nonlocal load_count
        load_count += 1
        loader_started.set()
        await allow_loader_to_finish.wait()
        return expected_image

    first_request = asyncio.create_task(cache.get_or_load("same-file-id", loader))
    await loader_started.wait()
    second_request = asyncio.create_task(cache.get_or_load("same-file-id", loader))
    await asyncio.sleep(0)
    allow_loader_to_finish.set()

    first_image, second_image = await asyncio.gather(first_request, second_request)

    assert first_image is expected_image
    assert second_image is expected_image
    assert load_count == 1
