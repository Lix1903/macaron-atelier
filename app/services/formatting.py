from decimal import Decimal
from html import escape

from app.database.repositories.carts import CartLine


def rubles(value: Decimal) -> str:
    amount = value.quantize(Decimal("1.00"))
    return f"{amount:,.2f}".replace(",", " ").replace(".00", "") + " ₽"


def cart_text(lines: list[CartLine]) -> str:
    if not lines:
        return "<b>Корзина пока пуста.</b>\nВыберите любимые макароны в каталоге."
    total = sum((line.subtotal for line in lines if line.product.is_available), Decimal(0))
    items = "\n".join(
        (
            f"• {escape(line.product.name)} × {line.quantity} — {rubles(line.subtotal)}"
            if line.product.is_available
            else f"• ⚠️ {escape(line.product.name)} × {line.quantity} — недоступен"
        )
        for line in lines
    )
    if any(not line.product.is_available for line in lines):
        return (
            f"<b>Ваша корзина</b>\n\n{items}\n\n"
            f"<b>Итого по доступным товарам: {rubles(total)}</b>\n"
            "Удалите недоступные товары, чтобы оформить заказ."
        )
    return f"<b>Ваша корзина</b>\n\n{items}\n\n<b>Итого: {rubles(total)}</b>"


def order_text(number: int, lines: list[CartLine], total: Decimal, details: dict[str, str]) -> str:
    items = "\n".join(f"• {escape(line.product.name)} × {line.quantity}" for line in lines)
    return (
        f"<b>Заказ №{number}</b>\n\n{items}\n\n<b>Итого: {rubles(total)}</b>\n\n"
        f"Имя: {escape(details['name'])}\n"
        f"Телефон: {escape(details['phone'])}\n"
        f"Доставка: {escape(details['delivery'])}\n"
        f"Комментарий: {escape(details['comment'])}"
    )
