import re
from datetime import datetime
from html import escape

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from app.config import get_settings
from app.database.models import Order, OrderItem, OrderStatus
from app.database.repositories.orders import get_order_with_items, list_orders, set_order_status
from app.database.session import session_factory
from app.filters.admin import IsAdmin
from app.handlers.utils import get_callback_message
from app.keyboards.orders import (
    cancel_order_confirmation_keyboard,
    order_detail_keyboard,
    orders_list_keyboard,
)
from app.services.formatting import rubles
from app.services.payments import cancel_active_order_payment
from app.services.tbank import TBankClient, TBankConfigurationError, TBankRequestError

router = Router(name="admin_orders")

ORDERS_PER_PAGE = 8
MAX_PAGE = 1_000_000
_MESSAGE_LIMIT_UNITS = 3_500
_FIELD_FRAGMENT_LENGTH = 450

_STATUS_LABELS = {
    OrderStatus.NEW.value: "🆕 Новый",
    OrderStatus.CONFIRMED.value: "✅ Подтверждён",
    OrderStatus.IN_PROGRESS.value: "👨‍🍳 В работе",
    OrderStatus.COMPLETED.value: "🎉 Выполнен",
    OrderStatus.CANCELLED.value: "❌ Отменён",
}


def _utf16_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _format_date(value: datetime | None) -> str:
    return value.strftime("%d.%m.%Y %H:%M") if value else "—"


def _status_label(status: str) -> str:
    return _STATUS_LABELS.get(status, "Неизвестный статус")


def _field_lines(label: str, value: str) -> list[str]:
    parts = [
        value[index : index + _FIELD_FRAGMENT_LENGTH]
        for index in range(0, len(value), _FIELD_FRAGMENT_LENGTH)
    ]
    if not parts:
        parts = [""]
    return [f"{label if index == 0 else '  '}{escape(part)}" for index, part in enumerate(parts)]


def _order_lines(order: Order, items: list[OrderItem]) -> list[str]:
    lines = [
        f"<b>Заказ №{order.id}</b>",
        f"Статус: <b>{escape(_status_label(order.status))}</b>",
        f"Создан: {_format_date(order.created_at)}",
        "",
        *_field_lines("Имя: ", order.customer_name),
        *_field_lines("Телефон: ", order.customer_phone),
        *_field_lines("Адрес доставки или самовывоза: ", order.delivery_address),
    ]
    if order.comment:
        lines.extend(_field_lines("Комментарий: ", order.comment))
    lines.extend(["", "<b>Состав заказа</b>"])
    if items:
        lines.extend(
            f"• {escape(item.product_name)} × {item.quantity} — {rubles(item.unit_price)} / шт."
            f" ({rubles(item.unit_price * item.quantity)})"
            for item in items
        )
    else:
        lines.append("Состав заказа не указан.")
    lines.extend(["", f"<b>Итого: {rubles(order.total)}</b>"])
    return lines


def _pack_lines(lines: list[str]) -> list[str]:
    chunks: list[str] = []
    current = ""
    for line in lines:
        candidate = f"{current}\n{line}" if current else line
        if current and _utf16_length(candidate) > _MESSAGE_LIMIT_UNITS:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _order_card_chunks(order: Order, items: list[OrderItem]) -> list[str]:
    lines = _order_lines(order, items)
    chunks = _pack_lines(lines)
    if len(chunks) == 1:
        return chunks
    # Keep the editable status header separate so status updates do not resend
    # or shift the longer, static order details posted below it.
    return [_pack_lines(lines[:3])[0], *_pack_lines(lines[3:])]


def _parse_page(value: str) -> int | None:
    if not re.fullmatch(r"\d{1,7}", value):
        return None
    page = int(value)
    return page if page <= MAX_PAGE else None


def _parse_order_and_page(parts: list[str], *, expected: int) -> tuple[int, int] | None:
    if len(parts) not in {expected, expected + 1} or not parts[0].isdigit():
        return None
    order_id = int(parts[0])
    if order_id < 1:
        return None
    page = _parse_page(parts[-1]) if len(parts) == expected + 1 else 0
    return (order_id, page) if page is not None else None


async def _show_orders_page(callback: CallbackQuery, page: int) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    async with session_factory() as session:
        orders = await list_orders(
            session,
            limit=ORDERS_PER_PAGE + 1,
            offset=page * ORDERS_PER_PAGE,
        )
    has_next = len(orders) > ORDERS_PER_PAGE
    shown_orders = orders[:ORDERS_PER_PAGE]
    if page == 0 and not shown_orders:
        text = "<b>Заказы</b>\n\nЗаказов пока нет."
    elif not shown_orders:
        text = "<b>Заказы</b>\n\nНа этой странице заказов нет."
    else:
        rows = [
            f"{_STATUS_LABELS.get(order.status, '📦')} <b>№{order.id}</b> — {rubles(order.total)}"
            f" · {_format_date(order.created_at)}"
            for order in shown_orders
        ]
        text = "<b>Заказы</b>\n\n" + "\n".join(rows)
    await message.edit_text(
        text,
        reply_markup=orders_list_keyboard(shown_orders, page=page, has_next=has_next),
    )
    await callback.answer()


async def _load_order(order_id: int) -> tuple[Order, list[OrderItem]] | None:
    async with session_factory() as session:
        return await get_order_with_items(session, order_id)


async def _show_order(callback: CallbackQuery, order_id: int, page: int, *, send_followups: bool) -> None:
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    details = await _load_order(order_id)
    if details is None:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    order, items = details
    chunks = _order_card_chunks(order, items)
    await message.edit_text(
        chunks[0],
        reply_markup=order_detail_keyboard(order, page=page),
    )
    if send_followups:
        for chunk in chunks[1:]:
            await message.answer(chunk)
    await callback.answer()


@router.callback_query(IsAdmin(), F.data == "orders:list")
async def orders_list_start(callback: CallbackQuery) -> None:
    await _show_orders_page(callback, 0)


@router.callback_query(IsAdmin(), F.data.startswith("orders:page:"))
async def orders_page(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    page = _parse_page(parts[2]) if len(parts) == 3 else None
    if page is None:
        await callback.answer("Некорректный номер страницы.", show_alert=True)
        return
    await _show_orders_page(callback, page)


@router.callback_query(IsAdmin(), F.data.startswith("orders:view:"))
async def order_open(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")[2:]
    parsed = _parse_order_and_page(parts, expected=1)
    if parsed is None:
        await callback.answer("Не удалось открыть заказ.", show_alert=True)
        return
    order_id, page = parsed
    await _show_order(callback, order_id, page, send_followups=True)


@router.callback_query(IsAdmin(), F.data.startswith("orders:status:"))
async def order_status_change(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")[2:]
    if len(parts) not in {2, 3}:
        await callback.answer("Некорректный статус заказа.", show_alert=True)
        return
    if not parts[0].isdigit() or int(parts[0]) < 1:
        await callback.answer("Некорректный номер заказа.", show_alert=True)
        return
    try:
        status = OrderStatus(parts[1])
    except ValueError:
        await callback.answer("Недопустимый статус заказа.", show_alert=True)
        return
    page = _parse_page(parts[2]) if len(parts) == 3 else 0
    if page is None:
        await callback.answer("Некорректный номер страницы.", show_alert=True)
        return
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    order_id = int(parts[0])
    if status is OrderStatus.CANCELLED:
        await _show_cancel_confirmation(callback, message, order_id, page)
        return

    try:
        async with session_factory.begin() as session:
            order = await set_order_status(session, order_id, status)
            details = await get_order_with_items(session, order_id) if order is not None else None
    except ValueError as error:
        await callback.answer(str(error), show_alert=True)
        return
    if details is None:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    await _edit_order_card(callback, message, details, page)


async def _show_cancel_confirmation(
    callback: CallbackQuery, message: Message, order_id: int, page: int
) -> None:
    details = await _load_order(order_id)
    if details is None:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    order, items = details
    chunks = _order_card_chunks(order, items)
    prompt = f"<b>Отменить заказ №{order.id}?</b>\nЭто действие сохранит заказ и его состав."
    if len(chunks) > 1:
        prompt = f"<b>Отменить заказ №{order.id}?</b>"
    await message.edit_text(
        prompt,
        reply_markup=cancel_order_confirmation_keyboard(order.id, page=page),
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("orders:cancel-confirm:"))
async def order_cancel_confirm(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")[2:]
    parsed = _parse_order_and_page(parts, expected=1)
    if parsed is None:
        await callback.answer("Не удалось отменить заказ.", show_alert=True)
        return
    order_id, page = parsed
    message = get_callback_message(callback)
    if message is None:
        await callback.answer()
        return
    try:
        async with session_factory.begin() as session:
            await cancel_active_order_payment(
                session,
                order_id=order_id,
                client=TBankClient(get_settings()),
            )
            order = await set_order_status(session, order_id, OrderStatus.CANCELLED)
            details = await get_order_with_items(session, order_id) if order is not None else None
    except (TBankConfigurationError, TBankRequestError):
        await callback.answer(
            "Не удалось безопасно остановить активную оплату. Заказ не отменён; "
            "проверьте статус платежа и попробуйте ещё раз.",
            show_alert=True,
        )
        return
    except ValueError as error:
        await callback.answer(str(error), show_alert=True)
        return
    if details is None:
        await callback.answer("Заказ не найден.", show_alert=True)
        return
    await _edit_order_card(callback, message, details, page)


@router.callback_query(IsAdmin(), F.data.startswith("orders:cancel-back:"))
async def order_cancel_back(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")[2:]
    parsed = _parse_order_and_page(parts, expected=1)
    if parsed is None:
        await callback.answer("Не удалось открыть заказ.", show_alert=True)
        return
    order_id, page = parsed
    await _show_order(callback, order_id, page, send_followups=False)


async def _edit_order_card(
    callback: CallbackQuery,
    message: Message,
    details: tuple[Order, list[OrderItem]],
    page: int,
) -> None:
    order, items = details
    chunks = _order_card_chunks(order, items)
    await message.edit_text(
        chunks[0],
        reply_markup=order_detail_keyboard(order, page=page),
    )
    await callback.answer()
