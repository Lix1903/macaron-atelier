import { useEffect, useState } from "react";
import { FeedbackPanel } from "../../components/FeedbackPanel";
import { deleteCartItem, getCart, getProductImage, updateCartItem } from "../../lib/api";
import type { CartItem, CartResponse } from "../../types/api";

type CartState = "loading" | "ready" | "error";

const rubles = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  maximumFractionDigits: 2,
});

function formatPrice(price: string): string {
  const amount = Number(price);
  return Number.isFinite(amount) ? rubles.format(amount) : `${price} ₽`;
}

export function CartPage({ onCheckout, demoMode = false }: { onCheckout: () => void; demoMode?: boolean }) {
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [cartState, setCartState] = useState<CartState>("loading");
  const [retryVersion, setRetryVersion] = useState(0);
  const [pendingProductId, setPendingProductId] = useState<number | null>(null);
  const [actionMessage, setActionMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setCartState("loading");

    void getCart(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setCart(result);
        setCartState("ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setCartState("error");
      });

    return () => controller.abort();
  }, [retryVersion]);

  const retry = () => setRetryVersion((version) => version + 1);

  const changeItem = async (item: CartItem, action: "increase" | "decrease" | "delete") => {
    setPendingProductId(item.product_id);
    setActionMessage("");
    try {
      if (action === "delete" || (action === "decrease" && item.quantity === 1)) {
        await deleteCartItem(item.product_id);
      } else {
        const quantity = action === "increase" ? item.quantity + 1 : item.quantity - 1;
        await updateCartItem(item.product_id, quantity);
      }
      setCart(await getCart());
      setCartState("ready");
    } catch {
      setActionMessage("Не удалось обновить корзину. Данные повторно загружены с сервера.");
      try {
        setCart(await getCart());
        setCartState("ready");
      } catch {
        setCartState("error");
      }
    } finally {
      setPendingProductId(null);
    }
  };

  if (cartState === "loading") {
    return (
      <section className="cart-section" aria-labelledby="cart-title" aria-busy="true">
        <div className="section-heading">
          <div>
            <p className="eyebrow">Ваш выбор</p>
            <h1 id="cart-title">Корзина</h1>
          </div>
        </div>
        <div className="cart-loading" role="status">
          <span className="loading-mark" aria-hidden="true" />
          <p>Проверяем корзину…</p>
        </div>
      </section>
    );
  }

  if (cartState === "error" || cart === null) {
    return (
      <section className="cart-section" aria-labelledby="cart-title">
        <div className="section-heading">
          <div>
            <p className="eyebrow">Ваш выбор</p>
            <h1 id="cart-title">Корзина</h1>
          </div>
        </div>
        <FeedbackPanel
          title="Не удалось загрузить корзину"
          message="Проверьте подключение и попробуйте ещё раз. Ваша корзина хранится на сервере."
          actionLabel="Повторить"
          onAction={retry}
        />
      </section>
    );
  }

  return (
    <section className="cart-section" aria-labelledby="cart-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Ваш выбор</p>
          <h1 id="cart-title">Корзина</h1>
        </div>
        <span className="section-heading__flourish" aria-hidden="true">
          ✳
        </span>
      </div>

      {actionMessage ? (
        <p className="cart-action-message" role="status">
          {actionMessage}
        </p>
      ) : null}

      {cart.items.length === 0 ? (
        <FeedbackPanel
          title="Корзина пока пуста"
          message="Выберите десерты в каталоге — здесь появятся ваши сладкие находки."
        />
      ) : (
        <>
          <div className="cart-list" aria-live="polite">
            {cart.items.map((item) => (
              <CartItemRow
                item={item}
                key={item.product_id}
                pending={pendingProductId === item.product_id}
                onChange={(action) => void changeItem(item, action)}
              />
            ))}
          </div>

          <div className="cart-total" aria-live="polite">
            <div>
              <p className="eyebrow">К оплате</p>
              <span>Итоговая сумма</span>
            </div>
            <strong>{formatPrice(cart.total)}</strong>
            <p className="cart-total__note">Недоступные товары не включены в сумму</p>
          </div>
          {cart.items.every((item) => item.is_available) ? (
            <button className="cart-checkout-button" disabled={demoMode} onClick={onCheckout} type="button">
              {demoMode ? "Оформление отключено в демо" : "Оформить заказ"}
            </button>
          ) : (
            <p className="cart-checkout-hint" role="status">
              Удалите недоступные товары, чтобы продолжить оформление.
            </p>
          )}
          {demoMode ? (
            <p className="cart-checkout-hint" role="status">
              Демо не создаёт заказы и не обращается к платёжным сервисам.
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}

interface CartItemRowProps {
  item: CartItem;
  pending: boolean;
  onChange: (action: "increase" | "decrease" | "delete") => void;
}

function CartItemRow({ item, pending, onChange }: CartItemRowProps) {
  return (
    <article className={`cart-item${item.is_available ? "" : " is-unavailable"}`}>
      <CartItemPhoto item={item} />
      <div className="cart-item__body">
        <div className="cart-item__heading">
          <div>
            <h2>{item.name}</h2>
            <p className="cart-item__price">{formatPrice(item.price)} за изделие</p>
          </div>
          {item.is_available ? (
            <strong className="cart-item__subtotal">{formatPrice(item.subtotal)}</strong>
          ) : (
            <span className="cart-item__unavailable">Временно недоступен</span>
          )}
        </div>

        {item.is_available ? (
          <div className="cart-item__controls" aria-label={`Количество: ${item.quantity}`}>
            <button
              aria-label={`Уменьшить количество: ${item.name}`}
              disabled={pending}
              onClick={() => onChange("decrease")}
              type="button"
            >
              ➖
            </button>
            <span aria-live="polite">{item.quantity}</span>
            <button
              aria-label={`Увеличить количество: ${item.name}`}
              disabled={pending || item.quantity >= 99}
              onClick={() => onChange("increase")}
              type="button"
            >
              ➕
            </button>
            <button
              className="cart-item__remove"
              disabled={pending}
              onClick={() => onChange("delete")}
              type="button"
            >
              🗑 Удалить
            </button>
          </div>
        ) : (
          <div className="cart-item__controls">
            <span className="cart-item__quantity">Количество: {item.quantity}</span>
            <button
              className="cart-item__remove"
              disabled={pending}
              onClick={() => onChange("delete")}
              type="button"
            >
              🗑 Удалить
            </button>
          </div>
        )}
      </div>
    </article>
  );
}

function CartItemPhoto({ item }: { item: CartItem }) {
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!item.image_url) {
      setPhotoUrl(null);
      return;
    }

    let objectUrl: string | null = null;
    const controller = new AbortController();
    void getProductImage(item.product_id, item.image_url, controller.signal)
      .then((image) => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(image);
        setPhotoUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) setPhotoUrl(null);
      });

    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [item.image_url, item.product_id]);

  return (
    <div className="cart-item__photo" aria-label={`Изображение десерта «${item.name}»`} role="img">
      {photoUrl ? (
        <img
          alt=""
          onError={() => {
            URL.revokeObjectURL(photoUrl);
            setPhotoUrl(null);
          }}
          src={photoUrl}
        />
      ) : (
        <span className="cart-item__macaron" aria-hidden="true">
          ✳
        </span>
      )}
    </div>
  );
}
