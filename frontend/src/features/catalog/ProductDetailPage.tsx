import { useEffect, useState } from "react";
import { FeedbackPanel } from "../../components/FeedbackPanel";
import {
  addCartItem,
  ApiError,
  deleteCartItem,
  getCart,
  getProduct,
  getProductImage,
  updateCartItem,
} from "../../lib/api";
import type { CartResponse, Product } from "../../types/api";

type DetailState = "loading" | "ready" | "error" | "not-found";
type CartAction = "add" | "increase" | "decrease";

interface ProductDetailPageProps {
  productId: number;
  onBack: () => void;
}

const rubles = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  maximumFractionDigits: 2,
});

function formatPrice(price: string): string {
  const amount = Number(price);
  return Number.isFinite(amount) ? rubles.format(amount) : `${price} ₽`;
}

export function ProductDetailPage({ productId, onBack }: ProductDetailPageProps) {
  const [product, setProduct] = useState<Product | null>(null);
  const [cartQuantity, setCartQuantity] = useState(0);
  const [detailState, setDetailState] = useState<DetailState>("loading");
  const [retryVersion, setRetryVersion] = useState(0);
  const [isUpdatingCart, setIsUpdatingCart] = useState(false);
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    setDetailState("loading");

    void Promise.all([
      getProduct(productId, controller.signal),
      getCart(controller.signal),
    ])
      .then(([loadedProduct, cart]) => {
        if (!active) return;
        setProduct(loadedProduct);
        setCartQuantity(findQuantity(cart, productId));
        setActionError("");
        setDetailState("ready");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setDetailState(error instanceof ApiError && error.status === 404 ? "not-found" : "error");
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [productId, retryVersion]);

  const retry = () => setRetryVersion((version) => version + 1);

  const changeCart = async (action: CartAction) => {
    if (!product || isUpdatingCart) return;

    setIsUpdatingCart(true);
    setActionError("");
    try {
      if (action === "add") {
        await addCartItem(product.id);
      } else if (action === "increase") {
        await updateCartItem(product.id, cartQuantity + 1);
      } else if (cartQuantity === 1) {
        await deleteCartItem(product.id);
      } else {
        await updateCartItem(product.id, cartQuantity - 1);
      }

      const refreshedCart = await getCart();
      setCartQuantity(findQuantity(refreshedCart, product.id));
    } catch (error) {
      setActionError(
        error instanceof ApiError && error.status === 409
          ? "Эту позицию больше нельзя изменить. Обновите данные товара."
          : "Не удалось синхронизировать корзину. Повторите попытку.",
      );
      try {
        const [freshProduct, freshCart] = await Promise.all([getProduct(product.id), getCart()]);
        setProduct(freshProduct);
        setCartQuantity(findQuantity(freshCart, product.id));
      } catch (refreshError) {
        if (refreshError instanceof ApiError && refreshError.status === 404) {
          setDetailState("not-found");
        }
      }
    } finally {
      setIsUpdatingCart(false);
    }
  };

  if (detailState === "loading") {
    return (
      <section className="product-detail" aria-labelledby="detail-loading-title" aria-busy="true">
        <button className="detail-back" onClick={onBack} type="button">
          <span aria-hidden="true">←</span> Вернуться в каталог
        </button>
        <div className="product-detail__loading">
          <div className="product-detail__loading-art" />
          <div className="product-detail__loading-copy" role="status">
            <span className="loading-mark" aria-hidden="true" />
            <p id="detail-loading-title">Открываем карточку десерта…</p>
          </div>
        </div>
      </section>
    );
  }

  if (detailState === "not-found") {
    return (
      <section className="product-detail__message" aria-label="Товар не найден">
        <button className="detail-back" onClick={onBack} type="button">
          <span aria-hidden="true">←</span> Вернуться в каталог
        </button>
        <FeedbackPanel
          title="Десерт не найден"
          message="Возможно, эту позицию уже убрали из каталога. Выберите другой десерт."
        />
      </section>
    );
  }

  if (detailState === "error" || product === null) {
    return (
      <section className="product-detail__message" aria-label="Ошибка загрузки товара">
        <button className="detail-back" onClick={onBack} type="button">
          <span aria-hidden="true">←</span> Вернуться в каталог
        </button>
        <FeedbackPanel
          title="Не удалось открыть товар"
          message="Проверьте соединение и попробуйте загрузить карточку ещё раз."
          actionLabel="Повторить"
          onAction={retry}
        />
      </section>
    );
  }

  return (
    <section className="product-detail" aria-labelledby="detail-title">
      <button className="detail-back" onClick={onBack} type="button">
        <span aria-hidden="true">←</span> Вернуться в каталог
      </button>

      <article className="product-detail__layout">
        <ProductDetailPhoto product={product} />

        <div className="product-detail__content">
          <p className="eyebrow">Коллекция Macaron Atelier</p>
          <h1 id="detail-title">{product.name}</h1>
          <p className="product-detail__description">
            {product.description || "Нежное авторское лакомство ручной работы."}
          </p>

          <div className="product-detail__price-row">
            <span>Цена за изделие</span>
            <strong>{formatPrice(product.price)}</strong>
          </div>

          {cartQuantity === 0 ? (
            <button
              className="product-detail__add"
              disabled={isUpdatingCart}
              onClick={() => void changeCart("add")}
              type="button"
            >
              {isUpdatingCart ? "Добавляем…" : "Добавить в корзину"}
            </button>
          ) : (
            <div className="product-detail__quantity" aria-label={`В корзине: ${cartQuantity}`}>
              <span className="product-detail__quantity-label">В корзине</span>
              <div className="product-detail__stepper">
                <button
                  aria-label={`Уменьшить количество: ${product.name}`}
                  disabled={isUpdatingCart}
                  onClick={() => void changeCart("decrease")}
                  type="button"
                >
                  ➖
                </button>
                <span aria-live="polite">{isUpdatingCart ? "…" : cartQuantity}</span>
                <button
                  aria-label={`Увеличить количество: ${product.name}`}
                  disabled={isUpdatingCart || cartQuantity >= 99}
                  onClick={() => void changeCart("increase")}
                  type="button"
                >
                  ➕
                </button>
              </div>
            </div>
          )}

          {actionError ? (
            <div className="product-detail__action-error" role="alert">
              <p>{actionError}</p>
              <button onClick={retry} type="button">
                Обновить данные
              </button>
            </div>
          ) : null}
          <p className="product-detail__reassurance">Количество и стоимость корзины обновляются с сервера.</p>
        </div>
      </article>
    </section>
  );
}

function ProductDetailPhoto({ product }: { product: Product }) {
  const [imageUrl, setImageUrl] = useState<string | null>(null);

  useEffect(() => {
    setImageUrl(null);
    if (!product.image_url) return;

    let objectUrl: string | null = null;
    const controller = new AbortController();
    void getProductImage(product.id, product.image_url, controller.signal)
      .then((image) => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(image);
        setImageUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) setImageUrl(null);
      });

    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [product.id, product.image_url]);

  const clearImage = () => {
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    setImageUrl(null);
  };

  return (
    <div
      className={`product-detail__art${imageUrl ? " has-photo" : ""}`}
      role="img"
      aria-label={imageUrl ? `Фотография десерта «${product.name}»` : `Иллюстрация десерта «${product.name}»`}
    >
      {imageUrl ? (
        <img alt="" className="product-detail__photo" onError={clearImage} src={imageUrl} />
      ) : (
        <>
          <span className="product-detail__sparkle product-detail__sparkle--top" aria-hidden="true">
            ✳
          </span>
          <span className="product-detail__macaron" aria-hidden="true">
            <span className="product-detail__macaron-top" />
            <span className="product-detail__macaron-filling" />
            <span className="product-detail__macaron-bottom" />
          </span>
          <span className="product-detail__photo-note">ФОТО ДЕСЕРТА</span>
        </>
      )}
    </div>
  );
}

function findQuantity(cart: CartResponse, productId: number): number {
  return cart.items.find((item) => item.product_id === productId)?.quantity ?? 0;
}
