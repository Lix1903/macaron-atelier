from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import case, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Cart,
    CartItem,
    Category,
    Order,
    OrderItem,
    OrderStatus,
    Payment,
    PaymentStatus,
    Product,
    User,
)
from app.database.repositories.carts import CartLine

DEFAULT_ORDER_PAGE_SIZE = 10
MAX_ORDER_PAGE_SIZE = 100


@dataclass(frozen=True)
class NewOrder:
    customer_name: str
    customer_phone: str
    delivery_address: str
    comment: str | None


class UnavailableCartProductsError(ValueError):
    def __init__(self, product_names: list[str]) -> None:
        self.product_names = tuple(product_names)
        super().__init__(f"Unavailable products in cart: {', '.join(product_names)}")


def _coerce_order_status(status: OrderStatus | str) -> OrderStatus:
    try:
        return OrderStatus(status)
    except ValueError as error:
        raise ValueError(f"Unsupported order status: {status!r}") from error


async def list_orders(
    session: AsyncSession,
    *,
    limit: int = DEFAULT_ORDER_PAGE_SIZE,
    offset: int = 0,
    status: OrderStatus | str | None = None,
    user_id: int | None = None,
    newest_first: bool = False,
) -> list[Order]:
    """Return one bounded page, with new orders and recent orders first."""
    if limit < 1:
        raise ValueError("limit must be positive")
    if offset < 0:
        raise ValueError("offset cannot be negative")
    limit = min(limit, MAX_ORDER_PAGE_SIZE)

    statement = select(Order)
    if user_id is not None:
        statement = statement.where(Order.user_id == user_id)
    if status is not None:
        statement = statement.where(Order.status == _coerce_order_status(status).value)
    if newest_first:
        statement = statement.order_by(Order.created_at.desc(), Order.id.desc())
    else:
        statement = statement.order_by(
            case((Order.status == OrderStatus.NEW.value, 0), else_=1),
            Order.created_at.desc(),
            Order.id.desc(),
        )
    statement = statement.offset(offset).limit(limit)
    result = await session.scalars(statement)
    return list(result.all())


async def get_order_with_items(
    session: AsyncSession, order_id: int, *, user_id: int | None = None
) -> tuple[Order, list[OrderItem]] | None:
    """Fetch an order and its saved item snapshots with two bounded queries."""
    statement = select(Order).where(Order.id == order_id)
    if user_id is not None:
        statement = statement.where(Order.user_id == user_id)
    order = await session.scalar(statement)
    if order is None:
        return None
    result = await session.scalars(
        select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)
    )
    return order, list(result.all())


async def set_order_status(session: AsyncSession, order_id: int, status: OrderStatus | str) -> Order | None:
    """Set a known status, returning None if the order does not exist."""
    valid_status = _coerce_order_status(status)
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        return None
    if (
        order.status in {OrderStatus.COMPLETED.value, OrderStatus.CANCELLED.value}
        and order.status != valid_status.value
    ):
        raise ValueError("Completed and cancelled orders cannot be reopened")
    if valid_status == OrderStatus.CANCELLED:
        payments = await session.scalars(
            select(Payment)
            .where(Payment.order_id == order.id)
            .order_by(Payment.id)
            .with_for_update()
        )
        attempts = list(payments.all())
        for payment in attempts:
            if payment.status == PaymentStatus.PENDING.value:
                payment.status = PaymentStatus.CANCELED.value
                payment.payment_url = None
        if order.payment_status not in {PaymentStatus.PAID.value, PaymentStatus.REFUNDED.value}:
            if any(payment.status == PaymentStatus.PAID.value for payment in attempts):
                order.payment_status = PaymentStatus.PAID.value
            elif any(payment.status == PaymentStatus.REFUNDED.value for payment in attempts):
                order.payment_status = PaymentStatus.REFUNDED.value
            else:
                order.payment_status = PaymentStatus.CANCELED.value
    order.status = valid_status.value
    await session.flush()
    return order


async def create_order_from_cart(
    session: AsyncSession, user: User, payload: NewOrder
) -> tuple[Order, list[CartLine]]:
    """Create immutable order rows using current cart prices, then empty the cart."""
    cart = await session.scalar(select(Cart).where(Cart.user_id == user.id).with_for_update())
    if cart is None:
        raise ValueError("Cart is empty")

    result = await session.execute(
        select(CartItem, Product, Category.is_active)
        .join(Product, CartItem.product_id == Product.id)
        .join(Category, Product.category_id == Category.id)
        .where(CartItem.cart_id == cart.id)
        .with_for_update(of=(CartItem, Product, Category))
    )
    lines = [
        CartLine(
            product=product,
            quantity=item.quantity,
            is_available=product.is_available and category_is_active,
        )
        for item, product, category_is_active in result.all()
    ]
    if not lines:
        raise ValueError("Cart is empty")
    unavailable = [line.product.name for line in lines if not line.is_available]
    if unavailable:
        raise UnavailableCartProductsError(unavailable)

    total: Decimal = sum((line.subtotal for line in lines), Decimal(0))
    order = Order(
        user_id=user.id,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        delivery_address=payload.delivery_address,
        comment=payload.comment,
        total=total,
    )
    session.add(order)
    await session.flush()

    for line in lines:
        session.add(
            OrderItem(
                order_id=order.id,
                product_id=line.product.id,
                product_name=line.product.name,
                unit_price=line.product.price,
                quantity=line.quantity,
            )
        )
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    user.phone = payload.customer_phone
    await session.flush()
    return order, lines
