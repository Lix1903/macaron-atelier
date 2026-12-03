"""Create or update the initial catalog in PostgreSQL.

Run after the container stack has started:
docker compose exec bot python -m scripts.seed_catalog
"""

import asyncio
from decimal import Decimal

from sqlalchemy import select

from app.database.models import Category, Product
from app.database.session import dispose_database, session_factory

CATALOG = [
    {
        "slug": "sets",
        "name": "🎁 Наборы",
        "position": 10,
        "products": [
            {
                "slug": "classic-6",
                "name": "Набор «Классика» — 6 шт.",
                "description": "Ваниль, малина, фисташка, шоколад, лимон и солёная карамель.",
                "price": "990.00",
                "position": 10,
            },
            {
                "slug": "gift-12",
                "name": "Подарочный набор — 12 шт.",
                "description": "Двенадцать макарон в подарочной коробке с лентой. Можно добавить открытку.",
                "price": "1790.00",
                "position": 20,
            },
            {
                "slug": "party-24",
                "name": "Набор для праздника — 24 шт.",
                "description": "Ассорти для семейного праздника, офиса или небольшого события.",
                "price": "3290.00",
                "position": 30,
            },
        ],
    },
    {
        "slug": "single",
        "name": "🍬 По одному",
        "position": 20,
        "products": [
            {
                "slug": "pistachio",
                "name": "Фисташка",
                "description": "Крем на белом шоколаде с фисташковой пастой.",
                "price": "170.00",
                "position": 10,
            },
            {
                "slug": "raspberry",
                "name": "Малина",
                "description": "Нежный крем с натуральным малиновым конфитюром.",
                "price": "170.00",
                "position": 20,
            },
            {
                "slug": "salted-caramel",
                "name": "Солёная карамель",
                "description": "Карамельный ганаш с лёгкой морской солью.",
                "price": "170.00",
                "position": 30,
            },
        ],
    },
]


async def seed() -> None:
    async with session_factory.begin() as session:
        for category_data in CATALOG:
            category = await session.scalar(select(Category).where(Category.slug == category_data["slug"]))
            if category is None:
                category = Category(
                    slug=category_data["slug"],
                    name=category_data["name"],
                    position=category_data["position"],
                )
                session.add(category)
                await session.flush()
            else:
                category.name = category_data["name"]
                category.position = category_data["position"]
                category.is_active = True

            for product_data in category_data["products"]:
                product = await session.scalar(select(Product).where(Product.slug == product_data["slug"]))
                if product is None:
                    product = Product(slug=product_data["slug"], category_id=category.id)
                    session.add(product)
                product.name = product_data["name"]
                product.description = product_data["description"]
                product.price = Decimal(product_data["price"])
                product.position = product_data["position"]
                product.is_available = True
    print("Каталог успешно добавлен или обновлён.")


async def main() -> None:
    try:
        await seed()
    finally:
        await dispose_database()


if __name__ == "__main__":
    asyncio.run(main())
