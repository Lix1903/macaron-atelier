from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.schemas.cart import (
    CartItemCreate,
    CartItemQuantityUpdate,
    CartItemResponse,
    CartResponse,
)
from app.api.schemas.catalog import product_image_url
from app.database.models import User
from app.database.repositories import carts as cart_repository
from app.database.repositories.catalog import get_public_product

router = APIRouter(dependencies=[Depends(get_current_user)], tags=["cart"])
MAX_CART_ITEM_QUANTITY = 99


@router.get("/cart", response_model=CartResponse)
async def get_cart(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> CartResponse:
    lines = await cart_repository.get_cart_lines(session, user.id)
    return _build_cart_response(lines)


@router.post("/cart/items", response_model=CartResponse)
async def add_cart_item(
    body: CartItemCreate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> CartResponse:
    product = await get_public_product(session, body.product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    lines = await cart_repository.get_cart_lines(session, user.id)
    current_line = next((line for line in lines if line.product.id == body.product_id), None)
    if current_line is not None and current_line.quantity >= MAX_CART_ITEM_QUANTITY:
        raise HTTPException(status_code=409, detail="Maximum cart quantity reached")

    await cart_repository.add_product(session, user.id, body.product_id)
    await session.commit()
    return _build_cart_response(await cart_repository.get_cart_lines(session, user.id))


@router.patch("/cart/items/{product_id}", response_model=CartResponse)
async def update_cart_item(
    body: CartItemQuantityUpdate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    product_id: Annotated[int, Path(gt=0)],
) -> CartResponse:
    lines = await cart_repository.get_cart_lines(session, user.id)
    current_line = next((line for line in lines if line.product.id == product_id), None)
    if current_line is None:
        raise HTTPException(status_code=404, detail="Cart item not found")
    if not current_line.is_available:
        raise HTTPException(status_code=409, detail="Product is no longer available")

    changed = await cart_repository.set_product_quantity(
        session,
        user.id,
        product_id,
        body.quantity,
    )
    if not changed:
        raise HTTPException(status_code=404, detail="Cart item not found")
    await session.commit()
    return _build_cart_response(await cart_repository.get_cart_lines(session, user.id))


@router.delete("/cart/items/{product_id}", response_model=CartResponse)
async def delete_cart_item(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    product_id: Annotated[int, Path(gt=0)],
) -> CartResponse:
    removed = await cart_repository.remove_product_from_cart(session, user.id, product_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Cart item not found")
    await session.commit()
    return _build_cart_response(await cart_repository.get_cart_lines(session, user.id))


def _build_cart_response(lines: list[cart_repository.CartLine]) -> CartResponse:
    items = [
        CartItemResponse(
            product_id=line.product.id,
            name=line.product.name,
            quantity=line.quantity,
            price=line.product.price,
            subtotal=line.subtotal,
            is_available=line.is_available,
            image_url=product_image_url(line.product.id, line.product.photo_file_id),
        )
        for line in lines
    ]
    total = sum((item.subtotal for item in items if item.is_available), start=Decimal("0.00"))
    return CartResponse(items=items, total=total)
