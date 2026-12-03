from pathlib import Path

FRONTEND_SRC = Path(__file__).parents[1] / "frontend" / "src"


def test_order_request_is_bounded_and_abort_does_not_auto_retry() -> None:
    api = (FRONTEND_SRC / "lib" / "api.ts").read_text()
    checkout = (FRONTEND_SRC / "features" / "checkout" / "CheckoutPage.tsx").read_text()
    create_order = api.split("export function createOrder(", maxsplit=1)[1].split(
        "export function getMe(", maxsplit=1
    )[0]

    assert "const ORDER_REQUEST_TIMEOUT_MS = 15_000;" in api
    assert "const controller = new AbortController();" in api
    assert "controller.abort();" in api
    assert "new ApiTimeoutError()" in api
    assert "Promise.race([" in api
    assert "clearTimeout(timeoutId)" in api
    assert create_order.count("requestAuthorized(") == 1
    assert "    false,\n  ).then((response) => parseOrderResponse" in create_order
    assert "parseOrderResponse(response" in create_order
    assert "Не удалось получить подтверждение. Заказ мог сохраниться" in checkout
    assert "isOrderOutcomeUnknown(error)" in checkout
    assert "проверьте «Мои заказы» в профиле перед повторной отправкой" in checkout


def test_checkout_locks_repeat_confirmation_and_always_clears_busy_state() -> None:
    checkout = (FRONTEND_SRC / "features" / "checkout" / "CheckoutPage.tsx").read_text()

    assert "const orderSubmitLock = useRef(false);" in checkout
    assert "if (orderSubmitLock.current) return;" in checkout
    assert "orderSubmitLock.current = true;" in checkout
    assert "orderSubmitLock.current = false;" in checkout
    assert "} finally {" in checkout
    assert "setBusy(false);" in checkout
    assert "disabled={busy}" in checkout


def test_checkout_timeout_and_empty_cart_copy_reflect_uncertain_order_outcome() -> None:
    checkout = (FRONTEND_SRC / "features" / "checkout" / "CheckoutPage.tsx").read_text()
    outcome = (FRONTEND_SRC / "lib" / "orderOutcome.mjs").read_text()

    assert 'error.name === "ApiTimeoutError"' in outcome
    assert "error.status === 408 || error.status >= 500" in outcome
    assert "response.ok" in outcome
    assert 'code: "order_outcome_unknown"' in checkout
    assert 'issue?.code === "cart_empty"' in checkout
    assert "проверьте «Мои заказы» в профиле" in checkout
    assert "Добавьте десерты в корзину, чтобы оформить заказ." in checkout


def test_checkout_only_shows_order_success_after_api_confirmation_and_preserves_failure_context() -> None:
    checkout = (FRONTEND_SRC / "features" / "checkout" / "CheckoutPage.tsx").read_text()
    api = (FRONTEND_SRC / "lib" / "api.ts").read_text()

    assert "const created = await createOrder({" in checkout
    assert "setOrder(created);" in checkout
    assert 'setPageState("success");' in checkout
    assert "Заказ сохранён, попробуйте ещё раз чуть позже." in checkout
    assert "Заказ мог сохраниться" in checkout
    assert "export function createOrder(data: OrderCreateRequest)" in api
    assert '"/api/v1/orders"' in api
    assert "clearCart" not in checkout
