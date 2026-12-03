from __future__ import annotations

from decimal import Decimal
from typing import SupportsInt, cast
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Order, OrderStatus, Payment, PaymentStatus
from app.services.tbank import TBankClient, TBankPaymentState, TBankRequestError


class OrderNotFoundError(LookupError):
    pass


class PaymentNotAvailableError(ValueError):
    pass


class PaymentAlreadyPaidError(ValueError):
    pass


class PaymentInitializationPendingError(ValueError):
    pass


class UnknownPaymentError(LookupError):
    pass


class InvalidNotificationError(ValueError):
    pass


async def latest_payment(
    session: AsyncSession,
    order_id: int,
    *,
    for_update: bool = False,
) -> Payment | None:
    statement = select(Payment).where(Payment.order_id == order_id).order_by(Payment.id.desc()).limit(1)
    if for_update:
        statement = statement.with_for_update()
    return await session.scalar(statement)


async def start_order_payment(
    session: AsyncSession,
    *,
    order_id: int,
    user_id: int,
    client: TBankClient,
) -> Payment:
    order = await session.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user_id).with_for_update()
    )
    if order is None:
        raise OrderNotFoundError
    if order.payment_status == PaymentStatus.REFUNDED.value:
        raise PaymentNotAvailableError

    successful_payment = await session.scalar(
        select(Payment)
        .where(
            Payment.order_id == order.id,
            Payment.provider == "tbank",
            Payment.status == PaymentStatus.PAID.value,
        )
        .order_by(Payment.id.desc())
        .limit(1)
    )
    if successful_payment is not None:
        order.payment_status = PaymentStatus.PAID.value
        return successful_payment
    if order.payment_status == PaymentStatus.PAID.value:
        raise PaymentAlreadyPaidError
    if order.status in {OrderStatus.CANCELLED.value, OrderStatus.COMPLETED.value}:
        raise PaymentNotAvailableError

    current_payment = await latest_payment(session, order.id)
    if current_payment and current_payment.status == PaymentStatus.PENDING.value:
        if not current_payment.payment_url or not current_payment.provider_payment_id:
            raise PaymentInitializationPendingError
        state = await _validated_tbank_state(client, current_payment, order)
        target_status = _payment_status_from_notification(state.status, state.success)
        if target_status is not None:
            await _apply_payment_transition(session, current_payment, order, target_status)
        if current_payment.status == PaymentStatus.PAID.value:
            return current_payment
        if current_payment.status == PaymentStatus.REFUNDED.value:
            raise PaymentNotAvailableError
        if current_payment.status == PaymentStatus.PENDING.value:
            return current_payment

    amount = _amount_in_kopecks(order.total)
    payment = Payment(
        order_id=order.id,
        provider="tbank",
        provider_order_id=f"ma-{order.id}-{uuid4().hex[:24]}",
        status=PaymentStatus.PENDING.value,
        amount=amount,
        currency="RUB",
    )
    session.add(payment)
    await session.flush()

    # Persist the unresolved attempt before crossing the network boundary. If Init times out after
    # T-Bank creates a payment, a later request sees this marker and cannot create a second charge.
    order.payment_status = PaymentStatus.PENDING.value
    await session.commit()

    result = await client.init_payment(
        internal_order_id=order.id,
        provider_order_id=payment.provider_order_id,
        amount=payment.amount,
        description=f"Заказ №{order.id}",
    )
    payment.provider_payment_id = result.payment_id
    payment.payment_url = result.payment_url
    await session.flush()
    return payment


async def cancel_active_order_payment(
    session: AsyncSession,
    *,
    order_id: int,
    client: TBankClient,
) -> None:
    """Stop the current unpaid provider attempt before an order is cancelled."""
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise OrderNotFoundError
    if order.status == OrderStatus.COMPLETED.value:
        raise ValueError("Completed orders cannot be cancelled")
    payment = await latest_payment(session, order.id, for_update=True)
    if payment is None or payment.status != PaymentStatus.PENDING.value:
        return
    if payment.provider != "tbank":
        return
    if not payment.provider_payment_id:
        raise PaymentInitializationPendingError

    state = await _validated_tbank_state(client, payment, order)
    target_status = _payment_status_from_notification(state.status, state.success)
    if target_status is not None:
        await _apply_payment_transition(session, payment, order, target_status)
        return

    provider_status = state.status.upper()
    if provider_status not in {"NEW", "FORM_SHOWED", "AUTHORIZED"}:
        raise TBankRequestError("T-Bank payment is in a state that cannot be safely cancelled")

    result = await client.cancel_payment(payment.provider_payment_id)
    cancelled_status = result.status.upper()
    if cancelled_status in {"CANCELED", "CANCELLED", "REVERSED"}:
        payment.status = PaymentStatus.CANCELED.value
        payment.payment_url = None
        if order.payment_status not in {PaymentStatus.PAID.value, PaymentStatus.REFUNDED.value}:
            order.payment_status = PaymentStatus.CANCELED.value
        await session.flush()
        return
    if cancelled_status == "CONFIRMED":
        await _apply_payment_transition(session, payment, order, PaymentStatus.PAID)
        return
    if cancelled_status == "REFUNDED":
        await _apply_payment_transition(session, payment, order, PaymentStatus.REFUNDED)
        return
    raise TBankRequestError("T-Bank did not confirm cancellation of the payment")


async def apply_tbank_notification(session: AsyncSession, fields: dict[str, object]) -> Payment:
    payment_id = fields.get("PaymentId")
    provider_order_id = fields.get("OrderId")
    amount = fields.get("Amount")
    status = fields.get("Status")
    if payment_id is None or not isinstance(provider_order_id, str) or status is None:
        raise InvalidNotificationError("Notification is missing payment identity or status")
    try:
        # Webhook JSON values are untyped here; int() performs the existing normalization.
        notification_amount = int(cast(SupportsInt, amount))  # T-Bank sends kopecks.
    except (TypeError, ValueError) as error:
        raise InvalidNotificationError("Notification has an invalid amount") from error

    payment_ref = await session.scalar(
        select(Payment)
        .where(Payment.provider == "tbank", Payment.provider_payment_id == str(payment_id))
    )
    if payment_ref is None or payment_ref.provider_order_id != provider_order_id:
        raise UnknownPaymentError
    order = await session.scalar(select(Order).where(Order.id == payment_ref.order_id).with_for_update())
    if order is None:
        raise UnknownPaymentError
    payment = await session.scalar(
        select(Payment)
        .where(Payment.id == payment_ref.id, Payment.provider == "tbank")
        .with_for_update()
    )
    if payment is None or payment.provider_order_id != provider_order_id:
        raise UnknownPaymentError
    if notification_amount != payment.amount or notification_amount != _amount_in_kopecks(order.total):
        raise InvalidNotificationError("Notification amount does not match the saved payment and order")

    if order.status == OrderStatus.CANCELLED.value:
        await _deactivate_cancelled_order_payment(session, payment, order)
        return payment

    target_status = _payment_status_from_notification(status, fields.get("Success"))
    if target_status is not None:
        await _apply_payment_transition(session, payment, order, target_status)
    return payment


async def refresh_order_payment_status(
    session: AsyncSession,
    *,
    order_id: int,
    user_id: int,
    client: TBankClient,
) -> PaymentStatus:
    order = await session.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user_id).with_for_update()
    )
    if order is None:
        raise OrderNotFoundError

    if order.payment_status in {PaymentStatus.PAID.value, PaymentStatus.REFUNDED.value}:
        return PaymentStatus(order.payment_status)

    if order.status == OrderStatus.CANCELLED.value:
        payment = await latest_payment(session, order.id, for_update=True)
        if payment is not None and payment.status in {
            PaymentStatus.PAID.value,
            PaymentStatus.REFUNDED.value,
        }:
            order.payment_status = payment.status
            await session.flush()
            return PaymentStatus(payment.status)
        if payment is not None and payment.status == PaymentStatus.PENDING.value:
            payment.status = PaymentStatus.CANCELED.value
            payment.payment_url = None
        order.payment_status = PaymentStatus.CANCELED.value
        await session.flush()
        return PaymentStatus.CANCELED

    payment = await latest_payment(session, order.id, for_update=True)
    if payment is None:
        return PaymentStatus(order.payment_status)
    if payment.status == PaymentStatus.PAID.value:
        order.payment_status = PaymentStatus.PAID.value
        await session.flush()
        return PaymentStatus.PAID
    if payment.status == PaymentStatus.REFUNDED.value:
        order.payment_status = PaymentStatus.REFUNDED.value
        await session.flush()
        return PaymentStatus.REFUNDED
    if payment.status != PaymentStatus.PENDING.value or not payment.provider_payment_id:
        return PaymentStatus(order.payment_status)

    state = await _validated_tbank_state(client, payment, order)

    target_status = _payment_status_from_notification(state.status, state.success)
    if target_status is not None:
        await _apply_payment_transition(session, payment, order, target_status)
    return PaymentStatus(order.payment_status)


async def _validated_tbank_state(
    client: TBankClient,
    payment: Payment,
    order: Order,
) -> TBankPaymentState:
    if not payment.provider_payment_id:
        raise TBankRequestError("Saved payment has no T-Bank PaymentId")
    state = await client.get_state(payment.provider_payment_id)
    if (
        state.terminal_key != client.settings.t_bank_terminal_key
        or state.payment_id != payment.provider_payment_id
        or state.order_id != payment.provider_order_id
        or state.amount != payment.amount
        or state.amount != _amount_in_kopecks(order.total)
    ):
        raise TBankRequestError("T-Bank GetState response does not match the saved payment")
    return state


async def _apply_payment_transition(
    session: AsyncSession,
    payment: Payment,
    order: Order,
    target_status: PaymentStatus,
) -> None:
    current_status = PaymentStatus(payment.status)
    if order.status == OrderStatus.CANCELLED.value:
        await _deactivate_cancelled_order_payment(session, payment, order)
        return
    if current_status == PaymentStatus.PAID:
        if target_status == PaymentStatus.REFUNDED and order.payment_status == PaymentStatus.PAID.value:
            payment.status = PaymentStatus.REFUNDED.value
            order.payment_status = PaymentStatus.REFUNDED.value
            await session.flush()
        return
    if current_status in {PaymentStatus.FAILED, PaymentStatus.CANCELED, PaymentStatus.REFUNDED}:
        return
    if current_status != PaymentStatus.PENDING:
        return

    current_payment = await latest_payment(session, order.id)
    if current_payment is None or current_payment.id != payment.id:
        return
    if order.payment_status in {PaymentStatus.PAID.value, PaymentStatus.REFUNDED.value}:
        return

    payment.status = target_status.value
    order.payment_status = target_status.value
    await session.flush()


async def _deactivate_cancelled_order_payment(
    session: AsyncSession,
    payment: Payment,
    order: Order,
) -> None:
    """Keep cancellation terminal while preserving any already recorded payment fact."""
    if payment.status == PaymentStatus.PENDING.value:
        payment.status = PaymentStatus.CANCELED.value
        payment.payment_url = None
    if order.payment_status == PaymentStatus.PAID.value or payment.status == PaymentStatus.PAID.value:
        order.payment_status = PaymentStatus.PAID.value
    elif order.payment_status == PaymentStatus.REFUNDED.value or payment.status == PaymentStatus.REFUNDED.value:
        order.payment_status = PaymentStatus.REFUNDED.value
    else:
        order.payment_status = PaymentStatus.CANCELED.value
    await session.flush()


def _amount_in_kopecks(total: Decimal) -> int:
    scaled = total * 100
    if scaled != scaled.to_integral_value() or scaled <= 0:
        raise PaymentNotAvailableError
    return int(scaled)


def _payment_status_from_notification(status: object, success: object) -> PaymentStatus | None:
    normalized = str(status).upper()
    if normalized == "CONFIRMED" and success is True:
        return PaymentStatus.PAID
    if normalized in {"AUTH_FAIL", "REJECTED", "DEADLINE_EXPIRED"}:
        return PaymentStatus.FAILED
    if normalized in {"CANCELED", "CANCELLED", "REVERSED"}:
        return PaymentStatus.CANCELED
    if normalized == "REFUNDED":
        return PaymentStatus.REFUNDED
    return None
