from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.database.models import Category, Product


async def list_categories(session: AsyncSession) -> list[Category]:
    result = await session.scalars(
        select(Category).where(Category.is_active.is_(True)).order_by(Category.position, Category.name)
    )
    return list(result)


async def get_category_by_slug(session: AsyncSession, slug: str) -> Category | None:
    return await session.scalar(select(Category).where(Category.slug == slug, Category.is_active.is_(True)))


async def get_category(session: AsyncSession, category_id: int) -> Category | None:
    return await session.get(Category, category_id)


async def create_category(session: AsyncSession, name: str, slug: str) -> Category:
    category = Category(name=name, slug=slug)
    session.add(category)
    await session.flush()
    return category


async def rename_category(session: AsyncSession, category_id: int, name: str) -> Category | None:
    category = await get_category(session, category_id)
    if category is None:
        return None
    category.name = name
    await session.flush()
    return category


async def list_available_products(session: AsyncSession, category_slug: str) -> list[Product]:
    result = await session.scalars(
        select(Product)
        .join(Category, Product.category_id == Category.id)
        .where(Category.slug == category_slug, Category.is_active.is_(True), Product.is_available.is_(True))
        .order_by(Product.position, Product.name)
    )
    return list(result)


async def list_public_products(
    session: AsyncSession,
    *,
    category_id: int | None = None,
) -> list[Product]:
    query = (
        select(Product)
        .join(Category, Product.category_id == Category.id)
        .where(Category.is_active.is_(True), Product.is_available.is_(True))
    )
    if category_id is not None:
        query = query.where(Product.category_id == category_id)

    result = await session.scalars(query.order_by(Product.position, Product.name))
    return list(result)


async def get_available_product(session: AsyncSession, product_id: int) -> Product | None:
    return await session.scalar(
        select(Product).where(Product.id == product_id, Product.is_available.is_(True))
    )


async def get_public_product(
    session: AsyncSession,
    product_id: int,
    *,
    include_photo_data: bool = False,
) -> Product | None:
    query = (
        select(Product)
        .join(Category, Product.category_id == Category.id)
        .where(
            Product.id == product_id,
            Product.is_available.is_(True),
            Category.is_active.is_(True),
        )
    )
    if include_photo_data:
        query = query.options(undefer(Product.photo_data))
    return await session.scalar(query)


async def list_products_for_admin(session: AsyncSession, category_id: int) -> list[Product]:
    result = await session.scalars(
        select(Product).where(Product.category_id == category_id).order_by(Product.position, Product.name)
    )
    return list(result)


async def get_product_for_admin(session: AsyncSession, product_id: int) -> Product | None:
    return await session.get(Product, product_id)


async def create_product(
    session: AsyncSession,
    *,
    category_id: int,
    slug: str,
    name: str,
    description: str,
    price: object,
    photo_file_id: str | None = None,
) -> Product:
    product = Product(
        category_id=category_id,
        slug=slug,
        name=name,
        description=description,
        price=price,
        photo_file_id=photo_file_id,
    )
    session.add(product)
    await session.flush()
    return product


async def update_product(session: AsyncSession, product_id: int, **fields: object) -> Product | None:
    product = await get_product_for_admin(session, product_id)
    if product is None:
        return None
    for field, value in fields.items():
        setattr(product, field, value)
    await session.flush()
    return product


async def toggle_product_availability(session: AsyncSession, product_id: int) -> Product | None:
    product = await get_product_for_admin(session, product_id)
    if product is None:
        return None
    product.is_available = not product.is_available
    await session.flush()
    return product


async def delete_product(session: AsyncSession, product_id: int) -> bool:
    product = await get_product_for_admin(session, product_id)
    if product is None:
        return False
    await session.delete(product)
    await session.flush()
    return True
