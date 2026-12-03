from decimal import Decimal
from hashlib import sha256

from pydantic import BaseModel, ConfigDict, Field, computed_field


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    slug: str
    name: str
    description: str
    price: Decimal
    photo_file_id: str | None = Field(exclude=True)

    @computed_field
    def image_url(self) -> str | None:
        return product_image_url(self.id, self.photo_file_id)


def product_image_url(product_id: int, photo_file_id: str | None) -> str | None:
    if photo_file_id is None:
        return None
    version = sha256(photo_file_id.encode()).hexdigest()[:12]
    return f"/api/v1/products/{product_id}/image?v={version}"


class HomeResponse(BaseModel):
    brand_name: str
    categories: list[CategoryResponse]
    products: list[ProductResponse]
