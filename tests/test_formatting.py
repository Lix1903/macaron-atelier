from decimal import Decimal
from types import SimpleNamespace

from app.database.repositories.carts import CartLine
from app.services.formatting import cart_text, rubles


def test_rubles_formats_currency() -> None:
    assert rubles(Decimal(990)) == "990 ₽"
    assert rubles(Decimal("1790.50")) == "1 790.50 ₽"


def test_cart_total_counts_only_available_products() -> None:
    available = CartLine(
        product=SimpleNamespace(name="Ваниль", price=Decimal(250), is_available=True),
        quantity=2,
    )
    unavailable = CartLine(
        product=SimpleNamespace(name="Роза", price=Decimal(400), is_available=False),
        quantity=3,
    )

    text = cart_text([available, unavailable])

    assert "Ваниль × 2 — 500 ₽" in text
    assert "⚠️ Роза × 3 — недоступен" in text
    assert "Итого по доступным товарам: 500 ₽" in text
    assert "Удалите недоступные товары, чтобы оформить заказ." in text
    assert "Роза × 3 — 1 200 ₽" not in text


def test_cart_text_keeps_existing_empty_cart_message() -> None:
    assert cart_text([]) == "<b>Корзина пока пуста.</b>\nВыберите любимые макароны в каталоге."
