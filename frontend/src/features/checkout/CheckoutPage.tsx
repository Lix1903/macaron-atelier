import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, createOrder, createOrderPayment, getCart } from "../../lib/api";
import { isOrderOutcomeUnknown } from "../../lib/orderOutcome.mjs";
import type { CartResponse, OrderCreatedResponse, PaymentStartResponse } from "../../types/api";
import { PaymentHandoff } from "../payments/PaymentHandoff";

type CheckoutPageState = "loading" | "load-error" | "empty" | "blocked" | "form" | "confirm" | "success" | "payment";

interface CheckoutForm {
  customer_name: string;
  customer_phone: string;
  delivery_address: string;
  comment: string;
}

interface CheckoutIssue {
  message: string;
  products: string[];
  code?: string;
}

const emptyForm: CheckoutForm = {
  customer_name: "",
  customer_phone: "",
  delivery_address: "",
  comment: "",
};

const rubles = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  maximumFractionDigits: 2,
});

function formatPrice(price: string): string {
  const amount = Number(price);
  return Number.isFinite(amount) ? rubles.format(amount) : `${price} ₽`;
}

export function CheckoutPage({
  onBack,
  onContinueShopping,
}: {
  onBack: () => void;
  onContinueShopping: () => void;
}) {
  const [pageState, setPageState] = useState<CheckoutPageState>("loading");
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [form, setForm] = useState<CheckoutForm>(emptyForm);
  const [order, setOrder] = useState<OrderCreatedResponse | null>(null);
  const [payment, setPayment] = useState<PaymentStartResponse | null>(null);
  const [issue, setIssue] = useState<CheckoutIssue | null>(null);
  const [busy, setBusy] = useState(false);
  const [paymentBusy, setPaymentBusy] = useState(false);
  const [paymentIssue, setPaymentIssue] = useState("");
  const [paymentAttempt, setPaymentAttempt] = useState(0);
  const [retryVersion, setRetryVersion] = useState(0);
  const orderSubmitLock = useRef(false);
  const paymentLock = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    setPageState("loading");

    void getCart(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setCart(result);
        if (result.items.length === 0) {
          setPageState("empty");
        } else if (result.items.some((item) => !item.is_available)) {
          setPageState("blocked");
          setIssue({
            message: "Сначала удалите недоступные товары из корзины.",
            products: result.items.filter((item) => !item.is_available).map((item) => item.name),
          });
        } else {
          setPageState("form");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setPageState("load-error");
      });

    return () => controller.abort();
  }, [retryVersion]);

  const updateField = (field: keyof CheckoutForm, value: string) => {
    setForm((current) => ({ ...current, [field]: value }));
  };

  const reviewOrder = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setIssue(null);
    try {
      const latestCart = await getCart();
      setCart(latestCart);
      if (latestCart.items.length === 0) {
        setPageState("empty");
      } else {
        const unavailable = latestCart.items.filter((item) => !item.is_available);
        if (unavailable.length > 0) {
          setIssue({
            message: "Заказ не отправлен: в корзине есть товары, которые больше не доступны.",
            products: unavailable.map((item) => item.name),
          });
          setPageState("blocked");
        } else {
          setPageState("confirm");
        }
      }
    } catch {
      setPageState("load-error");
    } finally {
      setBusy(false);
    }
  };

  const submitOrder = async () => {
    if (orderSubmitLock.current) return;
    orderSubmitLock.current = true;
    setBusy(true);
    setIssue(null);
    try {
      const created = await createOrder({
        customer_name: form.customer_name.trim(),
        customer_phone: form.customer_phone.trim(),
        delivery_address: form.delivery_address.trim(),
        comment: form.comment.trim() || null,
      });
      setOrder(created);
      setPageState("success");
    } catch (error) {
      const checkoutIssue = getCheckoutIssue(error);
      setIssue(checkoutIssue);
      if (checkoutIssue.products.length > 0) {
        setPageState("blocked");
      } else if (checkoutIssue.code === "cart_empty") {
        setPageState("empty");
      }
    } finally {
      orderSubmitLock.current = false;
      setBusy(false);
    }
  };

  const beginPayment = async () => {
    if (!order || paymentLock.current) return;
    paymentLock.current = true;
    setPaymentBusy(true);
    setPaymentIssue("");
    try {
      const payment = await createOrderPayment(order.id);
      setPayment(payment);
      setPaymentAttempt((current) => current + 1);
      setPageState("payment");
    } catch (error) {
      setPaymentIssue(
        error instanceof ApiError && error.status === 503
          ? "Онлайн-оплата ещё не подключена. Заказ сохранён — мы свяжемся с вами для подтверждения."
          : "Не удалось открыть оплату. Заказ сохранён, попробуйте ещё раз чуть позже.",
      );
    } finally {
      paymentLock.current = false;
      setPaymentBusy(false);
    }
  };

  return (
    <section className="checkout-section" aria-label="Оформление заказа" aria-busy={busy}>
      <button
        className="detail-back"
        disabled={busy}
        onClick={pageState === "success" ? onContinueShopping : onBack}
        type="button"
      >
        <span aria-hidden="true">←</span>
        {pageState === "success" ? "К каталогу" : "К корзине"}
      </button>

      {pageState === "loading" ? (
        <CheckoutLoading />
      ) : pageState === "load-error" ? (
        <div className="checkout-feedback">
          <p className="eyebrow">Оформление</p>
          <h1 id="checkout-title">Не удалось проверить корзину</h1>
          <p>Данные не отправлены. Проверьте соединение и загрузите корзину ещё раз.</p>
          <button className="checkout-secondary" onClick={() => setRetryVersion((value) => value + 1)} type="button">
            Повторить
          </button>
        </div>
      ) : pageState === "empty" ? (
        <div className="checkout-feedback">
          <p className="eyebrow">Оформление</p>
          <h1 id="checkout-title">Корзина пуста</h1>
          <p>
            {issue?.code === "cart_empty"
              ? issue.message
              : "Добавьте десерты в корзину, чтобы оформить заказ."}
          </p>
          <button className="checkout-secondary" onClick={onBack} type="button">
            Вернуться в корзину
          </button>
        </div>
      ) : pageState === "blocked" ? (
        <div className="checkout-feedback" role="alert">
          <p className="eyebrow">Проверка корзины</p>
          <h1 id="checkout-title">Заказ пока нельзя оформить</h1>
          <p>{issue?.message || "Удалите недоступные товары и начните оформление снова."}</p>
          {issue?.products.length ? (
            <ul className="checkout-issue-list">
              {issue.products.map((name, index) => <li key={`${name}-${index}`}>{name}</li>)}
            </ul>
          ) : null}
          <button className="checkout-secondary" onClick={onBack} type="button">
            Вернуться в корзину
          </button>
        </div>
      ) : pageState === "success" && order ? (
        <div className="checkout-success" role="status" aria-live="polite">
          <span className="checkout-success__seal" aria-hidden="true">✦</span>
          <p className="eyebrow">Заказ принят</p>
          <h1 id="checkout-title">Спасибо за ваш выбор</h1>
          <p className="checkout-success__number">Заказ №{order.id}</p>
          <p className="checkout-success__total">К оплате: {formatPrice(order.total)}</p>
          <p>Детали заказа сохранены. Статус оплаты подтвердит сервер после уведомления банка.</p>
          {paymentIssue ? <p className="checkout-inline-error" role="alert">{paymentIssue}</p> : null}
          <button
            className="checkout-primary"
            disabled={!order.can_pay || paymentBusy}
            onClick={() => void beginPayment()}
            type="button"
          >
            {paymentBusy ? "Готовим оплату…" : "Оплатить заказ"}
          </button>
          <button className="checkout-primary" onClick={onContinueShopping} type="button">
            Вернуться в каталог
          </button>
        </div>
      ) : pageState === "payment" && order && payment ? (
        <PaymentHandoff
          errorMessage={paymentIssue}
          key={paymentAttempt}
          initialStatus={payment.payment_status}
          onBack={() => setPageState("success")}
          onContinue={onContinueShopping}
          onRetry={() => void beginPayment()}
          paymentUrl={payment.payment_url}
          retryBusy={paymentBusy}
          total={order.total}
          orderId={order.id}
        />
      ) : pageState === "form" && cart ? (
        <>
          <header className="checkout-heading">
            <p className="eyebrow">Последний штрих</p>
            <h1 id="checkout-title">Оформление заказа</h1>
            <p>Оставьте контакты — мы уточним удобное время доставки.</p>
          </header>
          {issue ? <p className="checkout-inline-error" role="alert">{issue.message}</p> : null}
          <form className="checkout-form" onSubmit={(event) => void reviewOrder(event)}>
            <label>
              <span>Ваше имя</span>
              <input
                autoComplete="name"
                maxLength={128}
                minLength={2}
                name="customer_name"
                onChange={(event) => updateField("customer_name", event.currentTarget.value)}
                required
                value={form.customer_name}
              />
            </label>
            <label>
              <span>Телефон</span>
              <input
                autoComplete="tel"
                maxLength={32}
                minLength={5}
                name="customer_phone"
                onChange={(event) => updateField("customer_phone", event.currentTarget.value)}
                required
                type="tel"
                value={form.customer_phone}
              />
            </label>
            <label>
              <span>Адрес доставки</span>
              <input
                autoComplete="street-address"
                minLength={2}
                name="delivery_address"
                onChange={(event) => updateField("delivery_address", event.currentTarget.value)}
                placeholder="Или укажите «самовывоз»"
                required
                value={form.delivery_address}
              />
            </label>
            <label>
              <span>Комментарий <small>необязательно</small></span>
              <textarea
                name="comment"
                onChange={(event) => updateField("comment", event.currentTarget.value)}
                placeholder="Время доставки, текст для открытки…"
                rows={3}
                value={form.comment}
              />
            </label>

            <div className="checkout-total">
              <span>Сумма по данным сервера</span>
              <strong>{formatPrice(cart.total)}</strong>
            </div>
            <p className="checkout-payment-note">Способ оплаты будет показан после сохранения заказа.</p>
            <button className="checkout-primary" disabled={busy} type="submit">
              {busy ? "Проверяем корзину…" : "Проверить заказ"}
            </button>
          </form>
        </>
      ) : pageState === "confirm" && cart ? (
        <>
          <header className="checkout-heading">
            <p className="eyebrow">Проверьте детали</p>
            <h1 id="checkout-title">Всё верно?</h1>
            <p>Заказ отправится после подтверждения.</p>
          </header>
          <div className="checkout-review">
            <ul className="checkout-review__items">
              {cart.items.map((item) => (
                <li key={item.product_id}>
                  <span>{item.name} <small>× {item.quantity}</small></span>
                  <strong>{formatPrice(item.subtotal)}</strong>
                </li>
              ))}
            </ul>
            <div className="checkout-review__total">
              <span>Итого по данным сервера</span>
              <strong>{formatPrice(cart.total)}</strong>
            </div>
            <dl className="checkout-review__details">
              <div><dt>Имя</dt><dd>{form.customer_name}</dd></div>
              <div><dt>Телефон</dt><dd>{form.customer_phone}</dd></div>
              <div><dt>Доставка</dt><dd>{form.delivery_address}</dd></div>
              {form.comment.trim() ? <div><dt>Комментарий</dt><dd>{form.comment}</dd></div> : null}
            </dl>
          </div>
          {issue ? <p className="checkout-inline-error" role="alert">{issue.message}</p> : null}
          <div className="checkout-actions">
            <button className="checkout-secondary" disabled={busy} onClick={() => setPageState("form")} type="button">
              Изменить данные
            </button>
            <button className="checkout-primary" disabled={busy} onClick={() => void submitOrder()} type="button">
              {busy ? "Отправляем заказ…" : "Подтвердить заказ"}
            </button>
          </div>
        </>
      ) : null}
    </section>
  );
}

function CheckoutLoading() {
  return (
    <div className="checkout-loading" role="status" aria-live="polite">
      <span className="loading-mark" aria-hidden="true" />
      <p>Проверяем состав и сумму заказа…</p>
    </div>
  );
}

function getCheckoutIssue(error: unknown): CheckoutIssue {
  if (isOrderOutcomeUnknown(error)) {
    return {
      message:
        "Не удалось получить подтверждение. Заказ мог сохраниться — проверьте «Мои заказы» в профиле перед повторной отправкой.",
      products: [],
      code: "order_outcome_unknown",
    };
  }
  if (error instanceof ApiError && isRecord(error.detail)) {
    const message = typeof error.detail.message === "string" ? error.detail.message : "Не удалось отправить заказ.";
    const products = Array.isArray(error.detail.products)
      ? error.detail.products.filter((item): item is string => typeof item === "string")
      : [];
    if (error.detail.code === "unavailable_products") {
      return { message, products, code: "unavailable_products" };
    }
    if (error.detail.code === "cart_empty") {
      return {
        message: "Корзина уже пуста. Если вы уже подтверждали заказ, проверьте «Мои заказы» в профиле.",
        products: [],
        code: "cart_empty",
      };
    }
    return { message, products: [] };
  }
  return {
    message:
      error instanceof ApiError && error.status === 401
        ? "Не удалось подтвердить сеанс. Откройте Mini App в Telegram и попробуйте ещё раз."
        : "Заказ не подтверждён. Проверьте данные и попробуйте ещё раз.",
    products: [],
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
