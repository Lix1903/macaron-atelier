import { useEffect, useState, type FormEvent } from "react";
import { ApiError, createOrderPayment, getMe, getOrder, getOrders, updateMe } from "../../lib/api";
import type { OrderDetail, OrderListItem, PaymentStartResponse, ProfileResponse } from "../../types/api";
import { FeedbackPanel } from "../../components/FeedbackPanel";
import { PaymentHandoff } from "../payments/PaymentHandoff";
import { isLocalDemoSession } from "../../lib/localDemo";
import { getTelegramInitData } from "../../lib/telegram";

type ProfileView = "profile" | "orders" | "detail" | "payment";
type LoadState = "loading" | "ready" | "error";
const ORDERS_PAGE_SIZE = 100;

const rubles = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  maximumFractionDigits: 2,
});

const dateTime = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

const statusLabels: Record<OrderListItem["status"], string> = {
  new: "Новый",
  confirmed: "Подтверждён",
  in_progress: "Готовится",
  completed: "Выполнен",
  cancelled: "Отменён",
};

function formatPrice(value: string): string {
  const amount = Number(value);
  return Number.isFinite(amount) ? rubles.format(amount) : `${value} ₽`;
}

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : dateTime.format(date);
}

export function ProfilePage() {
  const localDemo = isLocalDemoSession(Boolean(getTelegramInitData()));
  const [view, setView] = useState<ProfileView>("profile");
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [profileState, setProfileState] = useState<LoadState>("loading");
  const [profileRetry, setProfileRetry] = useState(0);
  const [phoneEditing, setPhoneEditing] = useState(false);
  const [phoneDraft, setPhoneDraft] = useState("");
  const [phoneSaving, setPhoneSaving] = useState(false);
  const [phoneError, setPhoneError] = useState("");
  const [orders, setOrders] = useState<OrderListItem[]>([]);
  const [ordersState, setOrdersState] = useState<LoadState>("loading");
  const [ordersRetry, setOrdersRetry] = useState(0);
  const [ordersHasMore, setOrdersHasMore] = useState(false);
  const [ordersMoreLoading, setOrdersMoreLoading] = useState(false);
  const [ordersMoreError, setOrdersMoreError] = useState("");
  const [selectedOrderId, setSelectedOrderId] = useState<number | null>(null);
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [orderState, setOrderState] = useState<LoadState>("loading");
  const [orderRetry, setOrderRetry] = useState(0);
  const [paymentBusy, setPaymentBusy] = useState(false);
  const [paymentError, setPaymentError] = useState("");
  const [payment, setPayment] = useState<PaymentStartResponse | null>(null);
  const [paymentAttempt, setPaymentAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setProfileState("loading");
    void getMe(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setProfile(result);
        setPhoneDraft(result.phone || "");
        setProfileState("ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setProfileState("error");
      });
    return () => controller.abort();
  }, [profileRetry]);

  useEffect(() => {
    if (view !== "orders") return;
    const controller = new AbortController();
    setOrdersState("loading");
    void getOrders(0, ORDERS_PAGE_SIZE, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setOrders(result);
        setOrdersHasMore(result.length === ORDERS_PAGE_SIZE);
        setOrdersMoreError("");
        setOrdersState("ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setOrdersState("error");
      });
    return () => controller.abort();
  }, [view, ordersRetry]);

  useEffect(() => {
    if (view !== "detail" || selectedOrderId === null) return;
    const controller = new AbortController();
    setOrderState("loading");
    setOrder(null);
    void getOrder(selectedOrderId, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setOrder(result);
        setOrderState("ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setOrderState("error");
      });
    return () => controller.abort();
  }, [view, selectedOrderId, orderRetry]);

  const savePhone = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setPhoneSaving(true);
    setPhoneError("");
    try {
      const result = await updateMe({ phone: phoneDraft.trim() || null });
      setProfile(result);
      setPhoneDraft(result.phone || "");
      setPhoneEditing(false);
    } catch (error) {
      setPhoneError(
        error instanceof ApiError && error.status === 422
          ? "Укажите номер длиной от 5 до 32 символов или оставьте поле пустым."
          : "Не удалось сохранить телефон. Попробуйте ещё раз.",
      );
    } finally {
      setPhoneSaving(false);
    }
  };

  const openOrder = (orderId: number) => {
    setSelectedOrderId(orderId);
    setView("detail");
  };

  const returnToProfile = () => {
    setSelectedOrderId(null);
    setView("profile");
  };

  const returnToOrders = () => {
    setSelectedOrderId(null);
    setView("orders");
  };

  const beginOrderPayment = async () => {
    if (!order || paymentBusy) return;
    setPaymentBusy(true);
    setPaymentError("");
    try {
      const result = await createOrderPayment(order.id);
      setPayment(result);
      setPaymentAttempt((current) => current + 1);
      setView("payment");
    } catch (error) {
      setPaymentError(
        error instanceof ApiError && error.status === 503
          ? "Онлайн-оплата ещё не подключена."
          : "Не удалось открыть оплату. Попробуйте ещё раз.",
      );
    } finally {
      setPaymentBusy(false);
    }
  };

  const loadMoreOrders = async () => {
    setOrdersMoreLoading(true);
    setOrdersMoreError("");
    try {
      const nextPage = await getOrders(orders.length, ORDERS_PAGE_SIZE);
      setOrders((current) => [...current, ...nextPage]);
      setOrdersHasMore(nextPage.length === ORDERS_PAGE_SIZE);
    } catch {
      setOrdersMoreError("Не удалось загрузить следующие заказы.");
    } finally {
      setOrdersMoreLoading(false);
    }
  };

  if (view === "payment" && selectedOrderId !== null && payment) {
    return (
      <section className="checkout-section" aria-label="Оплата заказа">
        <PaymentHandoff
          key={paymentAttempt}
          errorMessage={paymentError}
          initialStatus={payment.payment_status}
          onBack={() => setView("detail")}
          onRetry={() => void beginOrderPayment()}
          paymentUrl={payment.payment_url}
          retryBusy={paymentBusy}
          total={order?.total}
          orderId={selectedOrderId}
        />
      </section>
    );
  }

  if (view === "orders") {
    return (
      <section className="profile-section" aria-labelledby="orders-title">
        <button className="detail-back" onClick={returnToProfile} type="button">
          <span aria-hidden="true">←</span> Профиль
        </button>
        <div className="section-heading profile-page-heading">
          <div>
            <p className="eyebrow">Ваши покупки</p>
            <h1 id="orders-title">Мои заказы</h1>
          </div>
          <span className="section-heading__flourish" aria-hidden="true">✳</span>
        </div>

        {ordersState === "loading" ? <ProfileLoading message="Загружаем историю заказов…" /> : null}
        {ordersState === "error" ? (
          <FeedbackPanel
            title="Не удалось загрузить заказы"
            message="Проверьте соединение и повторите запрос. История хранится на сервере."
            actionLabel="Повторить"
            onAction={() => setOrdersRetry((value) => value + 1)}
          />
        ) : null}
        {ordersState === "ready" && orders.length === 0 ? (
          <FeedbackPanel
            title="Заказов пока нет"
            message={localDemo ? "История заказов доступна в настоящем Mini App." : "Ваши покупки появятся здесь после оформления."}
          />
        ) : null}
        {ordersState === "ready" && orders.length > 0 ? (
          <ul className="order-history-list" aria-label="История заказов">
            {orders.map((item) => (
              <li key={item.id}>
                <button className="order-history-card" onClick={() => openOrder(item.id)} type="button">
                  <span className="order-history-card__main">
                    <span className="order-history-card__number">Заказ №{item.id}</span>
                    <span className="order-history-card__date">{formatDate(item.created_at)}</span>
                  </span>
                  <span className="order-history-card__side">
                    <strong>{formatPrice(item.total)}</strong>
                    <span className={`order-status order-status--${item.status}`}>{statusLabels[item.status]}</span>
                  </span>
                  <span className="order-history-card__arrow" aria-hidden="true">›</span>
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {ordersState === "ready" && ordersHasMore ? (
          <div className="order-history-more">
            {ordersMoreError ? <p role="alert">{ordersMoreError}</p> : null}
            <button className="profile-secondary" disabled={ordersMoreLoading} onClick={() => void loadMoreOrders()} type="button">
              {ordersMoreLoading ? "Загружаем…" : "Показать ещё"}
            </button>
          </div>
        ) : null}
      </section>
    );
  }

  if (view === "detail") {
    return (
      <section className="profile-section order-detail-section" aria-label="Детали заказа">
        <button className="detail-back" onClick={returnToOrders} type="button">
          <span aria-hidden="true">←</span> Мои заказы
        </button>
        {orderState === "loading" ? <ProfileLoading message="Загружаем заказ…" /> : null}
        {orderState === "error" ? (
          <FeedbackPanel
            title="Не удалось открыть заказ"
            message="Заказ мог быть удалён или временно недоступен. Повторите запрос или вернитесь к истории."
            actionLabel="Повторить"
            onAction={() => setOrderRetry((value) => value + 1)}
          />
        ) : null}
        {orderState === "ready" && order ? (
          <OrderDetailView
            order={order}
            onPay={() => void beginOrderPayment()}
            paymentBusy={paymentBusy}
            paymentError={paymentError}
          />
        ) : null}
      </section>
    );
  }

  return (
    <section className="profile-section" aria-labelledby="profile-title">
      <div className="section-heading profile-page-heading">
        <div>
          <p className="eyebrow">Личное пространство</p>
          <h1 id="profile-title">Профиль</h1>
        </div>
        <span className="section-heading__flourish" aria-hidden="true">✳</span>
      </div>

      {profileState === "loading" ? <ProfileLoading message="Загружаем профиль…" /> : null}
      {profileState === "error" ? (
        <FeedbackPanel
          title="Не удалось загрузить профиль"
          message="Проверьте подключение и попробуйте ещё раз."
          actionLabel="Повторить"
          onAction={() => setProfileRetry((value) => value + 1)}
        />
      ) : null}
      {profileState === "ready" && profile ? (
        <>
          <article className="profile-card" aria-label="Ваши данные">
            <div className="profile-card__identity">
              <span className="profile-card__monogram" aria-hidden="true">
                {profile.first_name.slice(0, 1).toLocaleUpperCase("ru-RU")}
              </span>
              <div>
                <h2>{profile.first_name}</h2>
                <p>
                  {profile.username
                    ? `@${profile.username}`
                    : localDemo
                      ? "Локальный демонстрационный профиль"
                      : "Имя из вашего Telegram-профиля"}
                </p>
              </div>
            </div>
            <dl className="profile-card__details">
              <div>
                <dt>{localDemo ? "Имя" : "Имя Telegram"}</dt>
                <dd>{profile.first_name}</dd>
              </div>
              <div>
                <dt>Username</dt>
                <dd>{profile.username ? `@${profile.username}` : "Не указан"}</dd>
              </div>
              <div>
                <dt>Телефон для связи</dt>
                <dd>{profile.phone || "Не указан"}</dd>
              </div>
            </dl>
            {phoneEditing ? (
              <form className="profile-phone-form" onSubmit={(event) => void savePhone(event)}>
                <label>
                  <span>Телефон для связи</span>
                  <input
                    autoComplete="tel"
                    maxLength={32}
                    minLength={5}
                    onChange={(event) => setPhoneDraft(event.currentTarget.value)}
                    type="tel"
                    value={phoneDraft}
                  />
                </label>
                <p className="profile-phone-form__hint">Оставьте поле пустым, чтобы убрать телефон.</p>
                {phoneError ? <p className="profile-phone-form__error" role="alert">{phoneError}</p> : null}
                <div className="profile-phone-form__actions">
                  <button className="profile-secondary" disabled={phoneSaving} onClick={() => {
                    setPhoneDraft(profile.phone || "");
                    setPhoneEditing(false);
                    setPhoneError("");
                  }} type="button">
                    Отмена
                  </button>
                  <button className="profile-primary" disabled={phoneSaving} type="submit">
                    {phoneSaving ? "Сохраняем…" : "Сохранить телефон"}
                  </button>
                </div>
              </form>
            ) : (
              <button className="profile-edit-phone" onClick={() => setPhoneEditing(true)} type="button">
                Изменить телефон
              </button>
            )}
          </article>

          <section className="profile-orders-entry" aria-labelledby="profile-orders-title">
            <div>
              <p className="eyebrow">Покупки</p>
              <h2 id="profile-orders-title">Мои заказы</h2>
              <p>{localDemo ? "История заказов будет доступна в Mini App." : "История и подробности оформленных заказов."}</p>
            </div>
            <button className="profile-orders-entry__button" onClick={() => setView("orders")} type="button">
              Открыть историю <span aria-hidden="true">→</span>
            </button>
          </section>
          <p className="profile-identity-note">
            {localDemo
              ? "Телефон для просмотра сохраняется только в этом браузере. Заказы и оплата отключены."
              : "Имя и username синхронизируются с Telegram и здесь не редактируются."}
          </p>
        </>
      ) : null}
    </section>
  );
}

function OrderDetailView({
  order,
  onPay,
  paymentBusy,
  paymentError,
}: {
  order: OrderDetail;
  onPay: () => void;
  paymentBusy: boolean;
  paymentError: string;
}) {
  const paymentLabels: Record<OrderDetail["payment_status"], string> = {
    pending: "Ожидает оплаты",
    paid: "Оплачен",
    failed: "Платёж не прошёл",
    canceled: "Оплата отменена",
    refunded: "Возвращён",
  };
  return (
    <>
      <div className="order-detail-heading">
        <div>
          <p className="eyebrow">Подробности покупки</p>
          <h1 id="order-detail-title">Заказ №{order.id}</h1>
          <p>{formatDate(order.created_at)}</p>
        </div>
        <span className={`order-status order-status--${order.status}`}>{statusLabels[order.status]}</span>
      </div>

      {order.items.length ? (
        <ul className="order-detail-items" aria-label="Позиции заказа">
          {order.items.map((item, index) => (
            <li key={`${item.name}-${index}`}>
              <div className="order-detail-item__name">
                <h2>{item.name}</h2>
                <p>{formatPrice(item.unit_price)} · {item.quantity} шт.</p>
              </div>
              <strong>{formatPrice(item.subtotal)}</strong>
            </li>
          ))}
        </ul>
      ) : (
        <FeedbackPanel title="В заказе нет сохранённых позиций" message="Сумма заказа сохранена отдельно." />
      )}

      <div className="order-detail-total">
        <span>Итого</span>
        <strong>{formatPrice(order.total)}</strong>
      </div>

      <section className="order-delivery-card" aria-label="Статус оплаты">
        <p className="eyebrow">Оплата</p>
        <h2>{paymentLabels[order.payment_status]}</h2>
        {order.can_pay ? (
          <button className="profile-primary" disabled={paymentBusy} onClick={onPay} type="button">
            {paymentBusy ? "Готовим оплату…" : "Оплатить заказ"}
          </button>
        ) : null}
        {paymentError ? <p role="alert">{paymentError}</p> : null}
      </section>

      <section className="order-delivery-card" aria-labelledby="order-delivery-title">
        <p className="eyebrow">Данные оформления</p>
        <h2 id="order-delivery-title">Получатель и доставка</h2>
        <dl>
          <div><dt>Имя</dt><dd>{order.customer_name}</dd></div>
          <div><dt>Телефон</dt><dd>{order.customer_phone}</dd></div>
          <div><dt>Адрес</dt><dd>{order.delivery_address}</dd></div>
          {order.comment ? <div><dt>Комментарий</dt><dd>{order.comment}</dd></div> : null}
        </dl>
      </section>
    </>
  );
}

function ProfileLoading({ message }: { message: string }) {
  return (
    <div className="profile-loading" role="status" aria-live="polite">
      <span className="loading-mark" aria-hidden="true" />
      <p>{message}</p>
    </div>
  );
}
