from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.models import Order, OrderStatus
from app.keyboards.utils import button_text
from app.services.formatting import rubles

_ORDER_MARKS = {
    OrderStatus.NEW.value: "🆕",
    OrderStatus.CONFIRMED.value: "✅",
    OrderStatus.IN_PROGRESS.value: "👨‍🍳",
    OrderStatus.COMPLETED.value: "🎉",
    OrderStatus.CANCELLED.value: "❌",
}
_STATUS_ACTIONS = (
    (OrderStatus.NEW, "🆕 Новый"),
    (OrderStatus.CONFIRMED, "✅ Подтвердить заказ"),
    (OrderStatus.IN_PROGRESS, "👨‍🍳 В работе"),
    (OrderStatus.COMPLETED, "🎉 Выполнен"),
)


def orders_list_keyboard(orders: list[Order], *, page: int, has_next: bool) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=button_text(
                    f"{_ORDER_MARKS.get(order.status, '📦')} Заказ №{order.id} · {rubles(order.total)}"
                ),
                callback_data=f"orders:view:{order.id}:{page}",
            )
        ]
        for order in orders
    ]
    navigation = []
    if page > 0:
        navigation.append(InlineKeyboardButton(text="← Назад", callback_data=f"orders:page:{page - 1}"))
    if has_next:
        navigation.append(InlineKeyboardButton(text="Далее →", callback_data=f"orders:page:{page + 1}"))
    if navigation:
        buttons.append(navigation)
    buttons.append([InlineKeyboardButton(text="← В админ-меню", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def order_detail_keyboard(order: Order, *, page: int) -> InlineKeyboardMarkup:
    buttons = []
    if order.status not in {OrderStatus.COMPLETED.value, OrderStatus.CANCELLED.value}:
        buttons.extend(
            [
                [
                    InlineKeyboardButton(
                        text=label, callback_data=f"orders:status:{order.id}:{status.value}:{page}"
                    )
                ]
                for status, label in _STATUS_ACTIONS
                if status.value != order.status
            ]
        )
        if order.status != OrderStatus.CANCELLED.value:
            buttons.append(
                [
                    InlineKeyboardButton(
                        text="❌ Отменить заказ", callback_data=f"orders:status:{order.id}:cancelled:{page}"
                    )
                ]
            )
    buttons.append([InlineKeyboardButton(text="← К списку заказов", callback_data=f"orders:page:{page}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def cancel_order_confirmation_keyboard(order_id: int, *, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Подтвердить отмену",
                    callback_data=f"orders:cancel-confirm:{order_id}:{page}",
                )
            ],
            [InlineKeyboardButton(text="← К заказу", callback_data=f"orders:cancel-back:{order_id}:{page}")],
        ]
    )
