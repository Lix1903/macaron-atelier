from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.database.repositories.carts import remove_product_from_cart


@pytest.mark.parametrize("quantity", [1, 8], ids=["single", "multiple"])
async def test_remove_product_from_cart_deletes_entire_line(quantity: int) -> None:
    item = SimpleNamespace(quantity=quantity)
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: item)),
        delete=AsyncMock(),
        flush=AsyncMock(),
    )

    removed = await remove_product_from_cart(session, user_id=17, product_id=23)

    assert removed is True
    session.delete.assert_awaited_once_with(item)
    session.flush.assert_awaited_once()
    assert item.quantity == quantity


async def test_remove_product_from_cart_returns_false_when_line_is_missing() -> None:
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: None)),
        delete=AsyncMock(),
        flush=AsyncMock(),
    )

    removed = await remove_product_from_cart(session, user_id=17, product_id=23)

    assert removed is False
    session.delete.assert_not_awaited()
    session.flush.assert_not_awaited()
