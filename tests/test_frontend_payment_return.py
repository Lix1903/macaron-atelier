from pathlib import Path

FRONTEND_ROOT = Path(__file__).parents[1] / "frontend" / "src"


def test_external_payment_return_without_telegram_data_is_public_and_neutral() -> None:
    app = (FRONTEND_ROOT / "app" / "App.tsx").read_text()
    public_page = (FRONTEND_ROOT / "features" / "checkout" / "PublicPaymentReturnPage.tsx").read_text()

    payment_return_guard = app.index('if (isPaymentReturn && !getTelegramInitData())')
    public_page_render = app.index("return <PublicPaymentReturnPage />", payment_return_guard)
    authenticated_app_render = app.index("return <CatalogPage />", public_page_render)

    assert payment_return_guard < public_page_render < authenticated_app_render
    assert "Оплата обрабатывается" in public_page
    assert "Вернитесь в Telegram" in public_page
    assert "authenticateWithTelegram" not in public_page
    assert "Authorization" not in public_page


def test_order_payment_state_refreshes_on_telegram_resume_without_polling() -> None:
    telegram = (FRONTEND_ROOT / "lib" / "telegram.ts").read_text()
    refresh_hook = (FRONTEND_ROOT / "features" / "payments" / "useOrderPaymentStatus.ts").read_text()

    assert 'onEvent?.("activated", notifyResume)' in telegram
    assert 'addEventListener("visibilitychange", handleVisibilityChange)' in telegram
    assert "refreshOrderPaymentStatus(orderId)" in refresh_hook
    assert "getOrder(orderId)" in refresh_hook
    assert "setTimeout" not in refresh_hook
