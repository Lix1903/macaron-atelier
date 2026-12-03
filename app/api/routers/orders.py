from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.schemas.orders import (
    OrderCreatedResponse,
    OrderCreateRequest,
    OrderDetailResponse,
    OrderItemResponse,
    OrderListItemResponse,
)
from app.database.models import OrderNotification, OrderStatus, Payment, PaymentStatus, User
from app.database.repositories.orders import (
    MAX_ORDER_PAGE_SIZE,
    NewOrder,
    UnavailableCartProductsError,
    create_order_from_cart,
    get_order_with_items,
    list_orders,
)
from app.services.formatting import order_text

router = APIRouter(dependencies=[Depends(get_current_user)], tags=["orders"])


@router.get("/orders", response_model=list[OrderListItemResponse])
async def get_orders(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    limit: Annotated[int, Query(ge=1, le=MAX_ORDER_PAGE_SIZE)] = MAX_ORDER_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderListItemResponse]:
    orders = await list_orders(
        session,
        limit=limit,
        offset=offset,
        user_id=user.id,
        newest_first=True,
    )
    return [
        OrderListItemResponse(
            id=order.id,
            created_at=order.created_at,
            total=order.total,
            status=OrderStatus(order.status),
        )
        for order in orders
    ]


@router.get("/orders/{order_id}", response_model=OrderDetailResponse)
async def get_order_detail(
    order_id: Annotated[int, Path(gt=0)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> OrderDetailResponse:
    result = await get_order_with_items(session, order_id, user_id=user.id)
    if result is None:
        raise HTTPException(status_code=404, detail="Order not found")

    order, items = result
    latest_payment = await session.scalar(
        select(Payment).where(Payment.order_id == order.id).order_by(Payment.id.desc()).limit(1)
    )
    payment_status = PaymentStatus(order.payment_status)
    if (
        order.status == OrderStatus.CANCELLED.value
        and payment_status not in {PaymentStatus.PAID, PaymentStatus.REFUNDED}
    ):
        payment_status = PaymentStatus.CANCELED
    can_pay = (
        payment_status not in {PaymentStatus.PAID, PaymentStatus.REFUNDED}
        and order.status not in {OrderStatus.CANCELLED.value, OrderStatus.COMPLETED.value}
    )
    return OrderDetailResponse(
        id=order.id,
        created_at=order.created_at,
        status=OrderStatus(order.status),
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        delivery_address=order.delivery_address,
        comment=order.comment,
        items=[
            OrderItemResponse(
                name=item.product_name,
                quantity=item.quantity,
                unit_price=item.unit_price,
            )
            for item in items
        ],
        total=order.total,
        payment_status=payment_status,
        can_pay=can_pay,
        payment_url=(
            latest_payment.payment_url
            if latest_payment is not None and latest_payment.status == PaymentStatus.PENDING.value
            and order.status != OrderStatus.CANCELLED.value
            else None
        ),
    )


@router.post("/orders", response_model=OrderCreatedResponse, status_code=201)
async def create_order(
    body: OrderCreateRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> OrderCreatedResponse:
    payload = NewOrder(
        customer_name=body.customer_name,
        customer_phone=body.customer_phone,
        delivery_address=body.delivery_address,
        comment=body.comment,
    )
    try:
        order, lines = await create_order_from_cart(session, user, payload)
    except UnavailableCartProductsError as error:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "unavailable_products",
                "message": "Заказ не оформлен. Удалите недоступные товары из корзины и повторите попытку.",
                "products": list(error.product_names),
            },
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=409,
            detail={"code": "cart_empty", "message": "Корзина пуста. Добавьте товары перед оформлением."},
        ) from None

    submitted = order_text(
        order.id,
        lines,
        order.total,
        {
            "name": payload.customer_name,
            "phone": payload.customer_phone,
            "delivery": payload.delivery_address,
            "comment": payload.comment or "нет",
        },
    )
    notification = OrderNotification(
        order_id=order.id,
        message=f"<b>Новая заявка 🍬</b>\n\n{submitted}",
    )
    session.add(notification)
    await session.flush()
    await session.commit()
    return OrderCreatedResponse(id=order.id, total=str(order.total))
