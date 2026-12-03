from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.dml import Delete

from app.database.models import Order
from app.database.repositories.orders import (
    NewOrder,
    UnavailableCartProductsError,
    create_order_from_cart,
)


class Rows:
    def __init__(self, values):
        self.values = values

    def all(self):
        return self.values


class FakeOrderSession:
    def __init__(self, products):
        self.cart = SimpleNamespace(id=10)
        self.cart_items = [SimpleNamespace(quantity=quantity) for _, quantity in products]
        self.rows = [
            (item, product, getattr(product, "category_is_active", True))
            for item, (product, _) in zip(self.cart_items, products, strict=True)
        ]
        self.added = []
        self.statements = []
        self.scalar = AsyncMock(return_value=self.cart)
        self.execute = AsyncMock(side_effect=self._execute)
        self.flush = AsyncMock()

    async def _execute(self, statement):
        self.statements.append(statement)
        if isinstance(statement, Delete):
            self.cart_items.clear()
        return Rows(self.rows)

    def add(self, value):
        self.added.append(value)
        if isinstance(value, Order):
            value.id = 4


def make_payload() -> NewOrder:
    return NewOrder(
        customer_name="Анна",
        customer_phone="+7 900 000-00-00",
        delivery_address="Москва",
        comment=None,
    )


def make_product(product_id: int, name: str, *, is_available: bool):
    return SimpleNamespace(
        id=product_id,
        name=name,
        price=Decimal(400),
        is_available=is_available,
    )


async def test_available_cart_product_is_ordered_and_cart_is_cleared() -> None:
    product = make_product(1, "Фисташка", is_available=True)
    session = FakeOrderSession([(product, 2)])
    user = SimpleNamespace(id=7, phone=None)

    order, lines = await create_order_from_cart(session, user, make_payload())

    assert order.id == 4
    assert order.total == Decimal(800)
    assert len(lines) == 1
    assert any(isinstance(row, Order) for row in session.added)
    assert session.cart_items == []
    assert user.phone == "+7 900 000-00-00"


async def test_hidden_cart_product_blocks_order_and_preserves_cart() -> None:
    product = make_product(1, "Роза", is_available=False)
    session = FakeOrderSession([(product, 1)])
    user = SimpleNamespace(id=7, phone=None)

    with pytest.raises(UnavailableCartProductsError) as error:
        await create_order_from_cart(session, user, make_payload())

    assert error.value.product_names == ("Роза",)
    assert not any(isinstance(row, Order) for row in session.added)
    assert session.cart_items and len(session.cart_items) == 1
    assert not any(isinstance(statement, Delete) for statement in session.statements)
    assert user.phone is None


async def test_hidden_product_is_detected_when_only_one_of_several_is_unavailable() -> None:
    available = make_product(1, "Ваниль", is_available=True)
    hidden = make_product(2, "Малина", is_available=False)
    session = FakeOrderSession([(available, 2), (hidden, 1)])

    with pytest.raises(UnavailableCartProductsError) as error:
        await create_order_from_cart(session, SimpleNamespace(id=7, phone=None), make_payload())

    assert error.value.product_names == ("Малина",)
    assert len(session.cart_items) == 2
    assert not any(isinstance(row, Order) for row in session.added)
    assert not any(isinstance(statement, Delete) for statement in session.statements)

    locked_query = session.statements[0]
    sql = str(locked_query.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE OF cart_items, products, categories" in sql


async def test_inactive_category_blocks_order_as_unavailable() -> None:
    product = make_product(1, "Фисташка", is_available=True)
    product.category_is_active = False
    session = FakeOrderSession([(product, 1)])

    with pytest.raises(UnavailableCartProductsError) as error:
        await create_order_from_cart(session, SimpleNamespace(id=7, phone=None), make_payload())

    assert error.value.product_names == ("Фисташка",)
    assert not any(isinstance(row, Order) for row in session.added)
    assert len(session.cart_items) == 1
