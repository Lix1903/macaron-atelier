import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.schemas.orders import PaymentStartResponse, PaymentStatusResponse
from app.config import get_settings
from app.database.models import PaymentStatus, User
from app.services.payments import (
    InvalidNotificationError,
    OrderNotFoundError,
    PaymentAlreadyPaidError,
    PaymentInitializationPendingError,
    PaymentNotAvailableError,
    UnknownPaymentError,
    apply_tbank_notification,
    refresh_order_payment_status,
    start_order_payment,
)
from app.services.tbank import TBankClient, TBankConfigurationError, TBankRequestError

router = APIRouter(tags=["payments"])
logger = logging.getLogger(__name__)


def get_tbank_client() -> TBankClient:
    return TBankClient(get_settings())


def _log_tbank_request_failure(error: TBankRequestError, *, order_id: int, operation: str) -> None:
    cause = error.__cause__
    if isinstance(cause, httpx.TimeoutException):
        category = "timeout"
    elif isinstance(cause, httpx.HTTPStatusError):
        category = "http_status"
    elif isinstance(cause, httpx.HTTPError):
        category = "transport"
    elif isinstance(cause, ValueError):
        category = "invalid_response"
    else:
        category = "provider_error"

    logger.warning(
        "T-Bank payment operation failed",
        extra={
            "order_id": order_id,
            "operation": operation,
            "category": category,
            "error_type": type(cause or error).__name__,
        },
    )


@router.post("/orders/{order_id}/payment")
async def create_order_payment(
    order_id: Annotated[int, Path(gt=0)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    client: Annotated[TBankClient, Depends(get_tbank_client)],
) -> PaymentStartResponse:
    try:
        client.require_configured()
        payment = await start_order_payment(
            session,
            order_id=order_id,
            user_id=user.id,
            client=client,
        )
        await session.commit()
    except TBankConfigurationError:
        raise HTTPException(status_code=503, detail={"code": "payment_not_configured"}) from None
    except OrderNotFoundError:
        raise HTTPException(status_code=404, detail="Order not found") from None
    except PaymentAlreadyPaidError:
        raise HTTPException(status_code=409, detail={"code": "payment_already_paid"}) from None
    except PaymentInitializationPendingError:
        raise HTTPException(status_code=409, detail={"code": "payment_initialization_pending"}) from None
    except PaymentNotAvailableError:
        raise HTTPException(status_code=409, detail={"code": "payment_not_available"}) from None
    except TBankRequestError as error:
        _log_tbank_request_failure(error, order_id=order_id, operation="init")
        raise HTTPException(status_code=502, detail={"code": "payment_provider_error"}) from None

    return PaymentStartResponse(
        payment_url=(payment.payment_url if payment.status == "pending" else None),
        payment_status=PaymentStatus(payment.status),
    )


@router.get("/orders/{order_id}/payment/status", response_model=PaymentStatusResponse)
async def get_order_payment_status(
    order_id: Annotated[int, Path(gt=0)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    client: Annotated[TBankClient, Depends(get_tbank_client)],
) -> PaymentStatusResponse:
    try:
        payment_status = await refresh_order_payment_status(
            session,
            order_id=order_id,
            user_id=user.id,
            client=client,
        )
        await session.commit()
    except TBankConfigurationError:
        raise HTTPException(status_code=503, detail={"code": "payment_not_configured"}) from None
    except OrderNotFoundError:
        raise HTTPException(status_code=404, detail="Order not found") from None
    except TBankRequestError as error:
        _log_tbank_request_failure(error, order_id=order_id, operation="status")
        raise HTTPException(status_code=502, detail={"code": "payment_provider_error"}) from None

    return PaymentStatusResponse(order_id=order_id, payment_status=payment_status)


@router.post("/payments/tbank/webhook", response_class=PlainTextResponse)
async def tbank_webhook(
    fields: dict[str, object],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    client: Annotated[TBankClient, Depends(get_tbank_client)],
) -> PlainTextResponse:
    if not client.has_signing_credentials:
        raise HTTPException(status_code=503, detail="Webhook is not configured")
    if not client.verify_notification(fields):
        logger.warning("Rejected T-Bank payment notification: invalid signature")
        raise HTTPException(status_code=401, detail="Invalid notification token")
    try:
        payment = await apply_tbank_notification(session, fields)
    except UnknownPaymentError:
        logger.warning("Rejected T-Bank payment notification: unknown or mismatched payment")
        raise HTTPException(status_code=404, detail="Unknown payment") from None
    except InvalidNotificationError:
        logger.warning("Rejected T-Bank payment notification: invalid payload or amount")
        raise HTTPException(status_code=400, detail="Invalid notification") from None
    await session.commit()
    logger.info(
        "Processed T-Bank payment notification",
        extra={
            "order_id": payment.order_id,
            "payment_id": payment.id,
            "payment_status": payment.status,
        },
    )
    return PlainTextResponse("OK")
