from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.database.models import OrderStatus, PaymentStatus


class OrderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_name: Annotated[str, Field(min_length=2, max_length=128)]
    customer_phone: Annotated[str, Field(min_length=5, max_length=32)]
    delivery_address: Annotated[str, Field(min_length=2)]
    comment: str | None = None

    @field_validator("comment", mode="before")
    @classmethod
    def normalize_comment(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() == "нет":
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value


class OrderCreatedResponse(BaseModel):
    id: int
    total: str
    payment_status: PaymentStatus = PaymentStatus.PENDING
    can_pay: bool = True


class PaymentStartResponse(BaseModel):
    payment_url: str | None
    payment_status: PaymentStatus


class PaymentStatusResponse(BaseModel):
    order_id: int
    payment_status: PaymentStatus


class OrderListItemResponse(BaseModel):
    id: int
    created_at: datetime
    total: Decimal
    status: OrderStatus


class OrderItemResponse(BaseModel):
    name: str
    quantity: int
    unit_price: Decimal

    @computed_field
    def subtotal(self) -> Decimal:
        return self.unit_price * self.quantity


class OrderDetailResponse(BaseModel):
    id: int
    created_at: datetime
    status: OrderStatus
    customer_name: str
    customer_phone: str
    delivery_address: str
    comment: str | None
    items: list[OrderItemResponse]
    total: Decimal
    payment_status: PaymentStatus
    can_pay: bool
    payment_url: str | None = None
