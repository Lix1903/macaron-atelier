from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class CartItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: Annotated[int, Field(gt=0)]


class CartItemQuantityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Annotated[int, Field(ge=1, le=99)]


class CartItemResponse(BaseModel):
    product_id: int
    name: str
    quantity: int
    price: Decimal
    subtotal: Decimal
    is_available: bool
    image_url: str | None


class CartResponse(BaseModel):
    items: list[CartItemResponse]
    total: Decimal
