import { useEffect, useState } from "react";
import { authenticateWithTelegram, getCategories, getHome, getProducts } from "../../lib/api";
import { getTelegramInitData, markTelegramAppReady } from "../../lib/telegram";
import { getTelegramStoreUrl } from "../../lib/telegramStoreUrl";
import { isLocalDemoSession } from "../../lib/localDemo";
import type { Category, Product } from "../../types/api";
import { BrandHeader } from "../../components/BrandHeader";
import { BottomNavigation, type AppTab } from "../../components/BottomNavigation";
import { FeedbackPanel } from "../../components/FeedbackPanel";
import { ProductCard } from "../../components/ProductCard";
import { CartPage } from "../cart/CartPage";
import { CheckoutPage } from "../checkout/CheckoutPage";
import { PaymentReturnPage } from "../checkout/PaymentReturnPage";
import { ProductDetailPage } from "./ProductDetailPage";
import { ProfilePage } from "../profile/ProfilePage";

type AppState = "starting" | "outside-telegram" | "loading" | "ready" | "error";
type ProductState = "loading" | "ready" | "error";

const featuredFlavorOrder: Record<string, number> = {
  pistachio: 0,
  raspberry: 1,
  "salted-caramel": 2,
};

function orderCatalogProducts(products: Product[]): Product[] {
  return [...products].sort(
    (first, second) =>
      (featuredFlavorOrder[first.slug] ?? 3) - (featuredFlavorOrder[second.slug] ?? 3),
  );
}

export function CatalogPage() {
  const localDemo = isLocalDemoSession(Boolean(getTelegramInitData()));
  const [appState, setAppState] = useState<AppState>("starting");
  const [productState, setProductState] = useState<ProductState>("loading");
  const [brandName, setBrandName] = useState("Macaron Atelier");
  const [categories, setCategories] = useState<Category[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [selectedCategory, setSelectedCategory] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<AppTab>("home");
  const [selectedProductId, setSelectedProductId] = useState<number | null>(null);
  const [checkoutOpen, setCheckoutOpen] = useState(false);
  const [loadVersion, setLoadVersion] = useState(0);
  const [startupVersion, setStartupVersion] = useState(0);
  const [paymentReturnOrderId, setPaymentReturnOrderId] = useState<number | null>(() => {
    const query = new URLSearchParams(window.location.search);
    const value = Number(query.get("order_id"));
    return query.get("payment_return") === "1" && Number.isInteger(value) && value > 0 ? value : null;
  });

  useEffect(() => {
    let active = true;
    const initData = getTelegramInitData();

    markTelegramAppReady();

    if (!initData && !isLocalDemoSession(false)) {
      setAppState("outside-telegram");
      return () => {
        active = false;
      };
    }

    setAppState("loading");
    const controller = new AbortController();

    void (async () => {
      try {
        if (initData) {
          await authenticateWithTelegram(initData);
        }
        const [home, categoryList] = await Promise.all([
          getHome(controller.signal),
          getCategories(controller.signal),
        ]);
        if (!active) return;

        setBrandName(home.brand_name || "Macaron Atelier");
        setCategories(categoryList);
        setAppState("ready");
      } catch {
        if (active) setAppState("error");
      }
    })();

    return () => {
      active = false;
      controller.abort();
    };
  }, [startupVersion]);

  useEffect(() => {
    if (appState !== "ready") return;

    let active = true;
    const controller = new AbortController();
    setProductState("loading");

    void (async () => {
      try {
        const result: Product[] = await getProducts(selectedCategory, controller.signal);

        if (!active) return;
        setProducts(result);
        setProductState("ready");
      } catch {
        if (active) setProductState("error");
      }
    })();

    return () => {
      active = false;
      controller.abort();
    };
  }, [appState, selectedCategory, loadVersion]);

  const retryStartup = () => {
    setAppState("loading");
    setStartupVersion((version) => version + 1);
  };

  const retryProducts = () => setLoadVersion((version) => version + 1);

  const selectTab = (tab: AppTab) => {
    setSelectedProductId(null);
    setCheckoutOpen(false);
    setActiveTab(tab);
    window.setTimeout(() => {
      if (tab === "catalog") {
        document.getElementById("catalog-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
      } else {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    }, 0);
  };

  const openProduct = (productId: number) => {
    setSelectedProductId(productId);
    setActiveTab("catalog");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const returnToCatalog = () => {
    setSelectedProductId(null);
    setActiveTab("catalog");
    window.setTimeout(() => {
      document.getElementById("catalog-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 0);
  };

  const continueShopping = () => {
    setCheckoutOpen(false);
    setActiveTab("catalog");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  if (appState === "outside-telegram") {
    return <CatalogEntry state="outside-telegram" storeUrl={getTelegramStoreUrl()} />;
  }

  if (appState === "starting" || appState === "loading") {
    return <CatalogEntry onOpenCatalog={() => setActiveTab("catalog")} state="loading" />;
  }

  if (appState === "error") {
    return <CatalogEntry onRetry={retryStartup} state="error" />;
  }

  const leavePaymentReturn = () => {
    const url = new URL(window.location.href);
    url.searchParams.delete("payment_return");
    url.searchParams.delete("order_id");
    window.history.replaceState({}, "", url);
    setPaymentReturnOrderId(null);
    continueShopping();
  };

  return (
    <main className="catalog-shell">
      <div className="catalog-container">
        <BrandHeader brandName={brandName} />
        {localDemo ? (
          <p className="local-demo-banner" role="status">
            Локальный просмотр: корзина сохраняется в этом браузере, заказы и оплата отключены.
          </p>
        ) : null}

        {(
          paymentReturnOrderId !== null ? (
            <PaymentReturnPage orderId={paymentReturnOrderId} onContinue={leavePaymentReturn} />
          ) : selectedProductId !== null ? (
            <ProductDetailPage
              key={selectedProductId}
              onBack={returnToCatalog}
              productId={selectedProductId}
            />
          ) : (
            <>
              {activeTab === "cart" ? (
                checkoutOpen ? (
                  <CheckoutPage
                    onBack={() => setCheckoutOpen(false)}
                    onContinueShopping={continueShopping}
                  />
                ) : (
                  <CartPage demoMode={localDemo} onCheckout={() => setCheckoutOpen(true)} />
                )
              ) : null}
              {activeTab === "profile" ? <ProfilePage /> : null}
              {activeTab === "home" ? (
                <section className="hero" aria-labelledby="hero-title">
                  <div className="hero__copy">
                    <p className="eyebrow">Авторская кондитерская</p>
                    <h1 id="hero-title">
                      <span>Macaron</span>
                      <span className="hero__title-accent">с душой</span>
                    </h1>
                    <p className="hero__description">
                      Авторские десерты, созданные вручную и с любовью к каждой детали.
                    </p>
                    <button className="hero__catalog-link" onClick={() => selectTab("catalog")} type="button">
                      Смотреть коллекцию <span aria-hidden="true">→</span>
                    </button>
                  </div>
                  <figure className="hero__artwork">
                    <img
                      alt="Фирменная композиция MACARON / Guzel Desserts с макаронами"
                      decoding="async"
                      height="1024"
                      src="/brand/guzel-desserts-logo.png"
                      width="1536"
                    />
                  </figure>
                </section>
              ) : null}

              {activeTab === "home" || activeTab === "catalog" ? (
                <section
                  className="catalog-section"
                  id="catalog-section"
                  aria-labelledby="collection-title"
                >
                  <div className="section-heading">
                    <div>
                      <p className="eyebrow">Коллекция</p>
                      <h2 id="collection-title">
                        Выберите своё удовольствие
                      </h2>
                    </div>
                    <span className="section-heading__flourish" aria-hidden="true">
                      ✳
                    </span>
                  </div>

                  <nav className="category-list" aria-label="Категории каталога">
                    <button
                      aria-pressed={selectedCategory === null}
                      className={`category-chip${selectedCategory === null ? " is-selected" : ""}`}
                      onClick={() => setSelectedCategory(null)}
                      type="button"
                    >
                      Всё
                    </button>
                    {categories.map((category) => (
                      <button
                        aria-pressed={selectedCategory === category.id}
                        className={`category-chip${selectedCategory === category.id ? " is-selected" : ""}`}
                        key={category.id}
                        onClick={() => setSelectedCategory(category.id)}
                        type="button"
                      >
                        {category.name}
                      </button>
                    ))}
                  </nav>

                  {productState === "loading" ? (
                    <ProductSkeletons />
                  ) : productState === "error" ? (
                    <FeedbackPanel
                      title="Не получилось загрузить десерты"
                      message="Категории на месте. Обновите список, когда соединение восстановится."
                      actionLabel="Загрузить снова"
                      onAction={retryProducts}
                    />
                  ) : products.length === 0 ? (
                    <FeedbackPanel
                      title={selectedCategory ? "В этой категории пока пусто" : "Коллекция готовится"}
                      message={
                        selectedCategory
                          ? "Загляните в другие категории — там могут ждать ваши любимые вкусы."
                          : "Скоро здесь появятся новые десерты ручной работы."
                      }
                    />
                  ) : (
                    <div className="product-grid" aria-live="polite">
                      {orderCatalogProducts(products).map((product) => (
                        <ProductCard
                          key={product.id}
                          onOpen={openProduct}
                          product={product}
                        />
                      ))}
                    </div>
                  )}
                </section>
              ) : null}

              {activeTab === "home" || activeTab === "catalog" ? (
                <p className="catalog-note">
                  <span aria-hidden="true">✦</span> Сделано вручную, с теплом и вниманием
                </p>
              ) : null}
            </>
          )
        )}

        {appState === "ready" && paymentReturnOrderId === null ? (
          <BottomNavigation activeTab={activeTab} onSelect={selectTab} />
        ) : null}
      </div>
    </main>
  );
}

interface CatalogEntryProps {
  state: "loading" | "outside-telegram" | "error";
  storeUrl?: string | null;
  onRetry?: () => void;
  onOpenCatalog?: () => void;
}

function CatalogEntry({ state, storeUrl, onRetry, onOpenCatalog }: CatalogEntryProps) {
  const loading = state === "loading";

  return (
    <main className={`catalog-entry catalog-entry--${state}`} aria-busy={loading}>
      <div className="catalog-entry__frame">
        <header className="catalog-entry__brand">
          <img
            alt="Guzel Desserts — Macaron Atelier"
            height="1024"
            src="/brand/guzel-desserts-logo.png"
            width="1536"
          />
        </header>

        <section className="catalog-entry__stage" aria-labelledby="catalog-entry-title">
          <div className="catalog-entry__copy">
            <p className="catalog-entry__eyebrow">Авторская кондитерская</p>
            <h1 id="catalog-entry-title">Macaron Atelier</h1>
            <p className="catalog-entry__tagline">Макаронс с душой</p>
            <p className="catalog-entry__description">
              Нежные макаронс ручной работы и подарочные наборы — для маленьких радостей и красивых
              поводов.
            </p>

            {loading ? (
              <>
                <p className="catalog-entry__status" role="status" aria-live="polite">
                  <span className="catalog-entry__spinner" aria-hidden="true" />
                  Открываем витрину десертов…
                </p>
                {onOpenCatalog ? (
                  <button className="catalog-entry__action" onClick={onOpenCatalog} type="button">
                    Открыть каталог
                  </button>
                ) : null}
              </>
            ) : null}

            {state === "outside-telegram" ? (
              <>
                <p className="catalog-entry__status" role="status">
                  Каталог и оформление заказа доступны в Telegram. Вернитесь в чат с Guzel Desserts и
                  выберите «🍰 Открыть магазин».
                </p>
                {storeUrl ? (
                  <a
                    className="catalog-entry__action"
                    href={storeUrl}
                    rel="noreferrer"
                    target="_blank"
                  >
                    Открыть магазин в Telegram <span aria-hidden="true">↗</span>
                  </a>
                ) : null}
              </>
            ) : null}

            {state === "error" ? (
              <>
                <p className="catalog-entry__status" role="alert">
                  Витрина пока не открылась. Проверьте соединение и попробуйте ещё раз.
                </p>
                {onRetry ? (
                  <button className="catalog-entry__action" onClick={onRetry} type="button">
                    Попробовать ещё раз
                  </button>
                ) : null}
              </>
            ) : null}
          </div>

          <figure className="catalog-entry__visual">
            <img
              alt="Ассорти макаронс с фисташкой, малиной и солёной карамелью"
              decoding="async"
              height="1086"
              src="/products/macaron-assortment.webp"
              width="1448"
            />
            <figcaption>Фисташка · малина · солёная карамель</figcaption>
          </figure>
        </section>
      </div>
    </main>
  );
}

function ProductSkeletons() {
  return (
    <div className="product-grid" aria-label="Загружаем десерты" aria-busy="true">
      {[0, 1, 2, 3].map((item) => (
        <div className="product-skeleton" key={item}>
          <div className="product-skeleton__art" />
          <div className="product-skeleton__line product-skeleton__line--title" />
          <div className="product-skeleton__line" />
          <div className="product-skeleton__line product-skeleton__line--short" />
        </div>
      ))}
    </div>
  );
}
