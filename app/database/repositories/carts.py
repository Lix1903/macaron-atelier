from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Cart, CartItem, Category, Product


@dataclass(frozen=True)
class CartLine:
    product: Product
    quantity: int
    is_available: bool = True

    @property
    def subtotal(self) -> Decimal:
        return self.product.price * self.quantity


async def _get_or_create_cart(session: AsyncSession, user_id: int) -> Cart:
    cart = await session.scalar(select(Cart).where(Cart.user_id == user_id).with_for_update())
    if cart is None:
        cart = Cart(user_id=user_id)
        session.add(cart)
        await session.flush()
    return cart


async def add_product(session: AsyncSession, user_id: int, product_id: int) -> None:
    cart = await _get_or_create_cart(session, user_id)
    item = await session.scalar(
        select(CartItem)
        .where(CartItem.cart_id == cart.id, CartItem.product_id == product_id)
        .with_for_update()
    )
    if item is None:
        session.add(CartItem(cart_id=cart.id, product_id=product_id, quantity=1))
    else:
        item.quantity += 1
    await session.flush()


async def decrease_product(session: AsyncSession, user_id: int, product_id: int) -> bool:
    result = await session.execute(
        select(CartItem)
        .join(Cart, CartItem.cart_id == Cart.id)
        .where(Cart.user_id == user_id, CartItem.product_id == product_id)
        .with_for_update()
    )
    item = result.scalar_one_or_none()
    if item is None:
        return False
    if item.quantity == 1:
        await session.delete(item)
    else:
        item.quantity -= 1
    await session.flush()
    return True


async def set_product_quantity(
    session: AsyncSession,
    user_id: int,
    product_id: int,
    quantity: int,
) -> bool:
    """Set one cart line's quantity, scoped to its owner's cart."""
    if quantity < 1:
        raise ValueError("Cart item quantity must be at least 1")

    result = await session.execute(
        select(CartItem)
        .join(Cart, CartItem.cart_id == Cart.id)
        .where(Cart.user_id == user_id, CartItem.product_id == product_id)
        .with_for_update()
    )
    item = result.scalar_one_or_none()
    if item is None:
        return False
    item.quantity = quantity
    await session.flush()
    return True


async def remove_product_from_cart(session: AsyncSession, user_id: int, product_id: int) -> bool:
    result = await session.execute(
        select(CartItem)
        .join(Cart, CartItem.cart_id == Cart.id)
        .where(Cart.user_id == user_id, CartItem.product_id == product_id)
        .with_for_update()
    )
    item = result.scalar_one_or_none()
    if item is None:
        return False
    await session.delete(item)
    await session.flush()
    return True


async def get_cart_lines(session: AsyncSession, user_id: int) -> list[CartLine]:
    result = await session.execute(
        select(CartItem, Product, Category.is_active)
        .join(Cart, CartItem.cart_id == Cart.id)
        .join(Product, CartItem.product_id == Product.id)
        .join(Category, Product.category_id == Category.id)
        .where(Cart.user_id == user_id)
        .order_by(CartItem.id)
    )
    return [
        CartLine(
            product=product,
            quantity=item.quantity,
            is_available=product.is_available and category_is_active,
        )
        for item, product, category_is_active in result.all()
    ]
