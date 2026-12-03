from aiogram.types import (
    KeyboardButton,
    MenuButtonWebApp,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

from app.config import get_settings


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🍬 Каталог"), KeyboardButton(text="🧺 Корзина")],
            [KeyboardButton(text="✨ Акции"), KeyboardButton(text="📍 Доставка и оплата")],
            [KeyboardButton(text="💬 Связаться с нами")],
        ],
        resize_keyboard=True,
    )


def mini_app_menu_button() -> MenuButtonWebApp:
    return MenuButtonWebApp(
        text="🍰 Открыть магазин",
        web_app=WebAppInfo(url=get_settings().mini_app_url),
    )


def phone_request_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Отправить номер телефона", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
