from pathlib import Path

FRONTEND_ROOT = Path(__file__).parents[1] / "frontend"
FRONTEND_SRC = FRONTEND_ROOT / "src"


def test_telegram_sdk_loads_before_app_and_raw_init_data_is_read() -> None:
    index = (FRONTEND_ROOT / "index.html").read_text()
    telegram = (FRONTEND_SRC / "lib" / "telegram.ts").read_text()
    sdk_position = index.index("telegram.org/js/telegram-web-app.js")
    app_position = index.index('type="module" src="/src/main.tsx"')
    sdk_tag = index[index.rfind("<script", 0, sdk_position) : index.index(">", sdk_position) + 1]

    assert sdk_position < app_position
    assert "async" not in sdk_tag
    assert "defer" not in sdk_tag
    assert "window.Telegram?.WebApp?.initData" in telegram
    assert "initDataUnsafe" not in telegram
    assert "URLSearchParams" not in telegram


def test_catalog_initializes_telegram_then_authenticates_with_raw_init_data() -> None:
    catalog = (FRONTEND_SRC / "features" / "catalog" / "CatalogPage.tsx").read_text()

    ready_position = catalog.index("markTelegramAppReady();")
    missing_data_position = catalog.index("if (!initData && !isLocalDemoSession(false))")
    init_data_guard_position = catalog.index("if (initData) {")
    auth_position = catalog.index("await authenticateWithTelegram(initData)")
    api_load_position = catalog.index("getHome(controller.signal)")

    assert ready_position < missing_data_position < init_data_guard_position < auth_position < api_load_position
    assert catalog.index('setAppState("ready")') > api_load_position
    assert 'if (appState === "outside-telegram")' in catalog
    assert '<CatalogEntry state="outside-telegram" storeUrl={getTelegramStoreUrl()} />' in catalog


def test_telegram_auth_posts_raw_init_data_and_keeps_bearer_session() -> None:
    api = (FRONTEND_SRC / "lib" / "api.ts").read_text()

    assert '"/api/v1/auth/telegram"' in api or "${apiBaseUrl}/api/v1/auth/telegram" in api
    assert "body: JSON.stringify({ initData })" in api
    assert "accessToken = data.access_token" in api
    assert 'headers.set("Authorization", `Bearer ${accessToken}`)' in api
    assert all("initDataUnsafe" not in source.read_text() for source in FRONTEND_SRC.rglob("*.ts*"))


def test_missing_init_data_keeps_local_demo_and_outside_telegram_paths() -> None:
    catalog = (FRONTEND_SRC / "features" / "catalog" / "CatalogPage.tsx").read_text()
    local_demo = (FRONTEND_SRC / "lib" / "localDemo.ts").read_text()

    assert "const localDemo = isLocalDemoSession(Boolean(getTelegramInitData()));" in catalog
    assert "isLocalDemoSession(false)" in catalog
    assert "setAppState(\"outside-telegram\")" in catalog
    assert "import.meta.env.DEV" in local_demo
    assert 'window.location.hostname === "localhost"' in local_demo


def test_authenticated_ready_session_loads_products_for_catalog() -> None:
    catalog = (FRONTEND_SRC / "features" / "catalog" / "CatalogPage.tsx").read_text()

    ready_position = catalog.index('setAppState("ready")')
    products_gate_position = catalog.index('if (appState !== "ready") return;')
    products_position = catalog.index("getProducts(selectedCategory, controller.signal)")
    products_render_position = catalog.index("orderCatalogProducts(products).map((product)")

    assert ready_position < products_position < products_render_position
    assert products_gate_position < products_position
    assert "}, [appState, selectedCategory, loadVersion]);" in catalog
    assert 'setActiveTab("catalog")' in catalog
    assert 'activeTab === "home" || activeTab === "catalog"' in catalog
    assert '<BottomNavigation activeTab={activeTab} onSelect={selectTab} />' in catalog
