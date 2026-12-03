from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.image_cache import CachedImage, product_image_cache
from app.api.schemas.catalog import CategoryResponse, HomeResponse, ProductResponse
from app.config import get_settings
from app.database.repositories.catalog import (
    get_public_product,
    list_categories,
    list_public_products,
)
from app.services.product_images import MAX_PRODUCT_IMAGE_BYTES

router = APIRouter(dependencies=[Depends(get_current_user)], tags=["catalog"])


@router.get("/home", response_model=HomeResponse)
async def home(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> HomeResponse:
    categories = await list_categories(session)
    products = await list_public_products(session)
    return HomeResponse(
        brand_name=get_settings().business_name,
        categories=[CategoryResponse.model_validate(category) for category in categories],
        products=[ProductResponse.model_validate(product) for product in products],
    )


@router.get("/categories", response_model=list[CategoryResponse])
async def categories(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[CategoryResponse]:
    categories = await list_categories(session)
    return [CategoryResponse.model_validate(category) for category in categories]


@router.get("/products", response_model=list[ProductResponse])
async def products(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    category_id: Annotated[int | None, Query(gt=0)] = None,
) -> list[ProductResponse]:
    products = await list_public_products(session, category_id=category_id)
    return [ProductResponse.model_validate(product) for product in products]


@router.get("/products/{product_id}/image", response_model=None)
async def product_image(
    product_id: int,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    product = await get_public_product(session, product_id, include_photo_data=True)
    if product is None or product.photo_file_id is None:
        raise HTTPException(status_code=404, detail="Product image not found")
    if product.photo_data is None or product.photo_content_type is None:
        raise HTTPException(
            status_code=503,
            detail="Product image is being prepared",
            headers={"Retry-After": "10"},
        )

    if len(product.photo_data) > MAX_PRODUCT_IMAGE_BYTES or product.photo_content_type not in {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/bmp",
    }:
        raise HTTPException(status_code=502, detail="Product image is invalid")

    photo_file_id = product.photo_file_id
    photo_data = product.photo_data
    photo_content_type = product.photo_content_type
    assert photo_file_id is not None
    assert photo_data is not None
    assert photo_content_type is not None
    image = await product_image_cache.get_or_load(
        photo_file_id,
        lambda: _cached_image(photo_data, photo_content_type),
    )

    return Response(
        content=image.content,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, max-age=60",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/products/{product_id}", response_model=ProductResponse)
async def product_detail(
    product_id: int,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProductResponse:
    product = await get_public_product(session, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return ProductResponse.model_validate(product)


async def _cached_image(content: bytes, content_type: str) -> CachedImage:
    return CachedImage(content=content, content_type=content_type)
