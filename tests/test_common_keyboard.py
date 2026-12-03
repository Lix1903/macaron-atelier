from app.keyboards.common import main_menu, mini_app_menu_button


def test_mini_app_opens_from_telegram_menu_button() -> None:
    button = mini_app_menu_button()

    assert button.model_dump(exclude_unset=True) == {
        "text": "🍰 Открыть магазин",
        "web_app": {"url": "http://localhost:5173/"},
    }


def test_main_reply_keyboard_keeps_existing_bot_actions() -> None:
    buttons = [button for row in main_menu().keyboard for button in row]

    assert [button.text for button in buttons] == [
        "🍬 Каталог",
        "🧺 Корзина",
        "✨ Акции",
        "📍 Доставка и оплата",
        "💬 Связаться с нами",
    ]
