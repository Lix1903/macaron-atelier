import type { PaymentStatus } from "../../types/api";
import { openPaymentLink } from "../../lib/telegram";
import { useOrderPaymentStatus } from "./useOrderPaymentStatus";

const paymentLabels: Record<PaymentStatus, string> = {
  pending: "Проверяем оплату…",
  paid: "Оплата подтверждена",
  failed: "Платёж не прошёл",
  canceled: "Оплата отменена",
  refunded: "Платёж возвращён",
};

export function PaymentHandoff({
  orderId,
  paymentUrl,
  initialStatus,
  total,
  refreshOnMount = false,
  returning = false,
  retryBusy = false,
  errorMessage = "",
  onRetry,
  onBack,
  onContinue,
}: {
  orderId: number;
  paymentUrl: string | null;
  initialStatus: PaymentStatus;
  total?: string;
  refreshOnMount?: boolean;
  returning?: boolean;
  retryBusy?: boolean;
  errorMessage?: string;
  onRetry?: () => void;
  onBack?: () => void;
  onContinue?: () => void;
}) {
  const { order, paymentStatus, refresh, refreshing, refreshError } = useOrderPaymentStatus(
    orderId,
    initialStatus,
    refreshOnMount,
  );
  const status = order?.payment_status ?? paymentStatus;
  const amount = order?.total ?? total;
  const availablePaymentUrl = order?.payment_url ?? paymentUrl;
  const heading = status === "paid"
    ? paymentLabels.paid
    : status === "pending"
      ? returning ? paymentLabels.pending : "Перейдите к оплате"
      : paymentLabels[status];

  return (
    <div className="checkout-success payment-handoff" aria-labelledby="payment-handoff-title">
      <span className="checkout-success__seal" aria-hidden="true">✦</span>
      <p className="eyebrow">Заказ №{orderId}</p>
      <h1 id="payment-handoff-title">{heading}</h1>
      {amount ? <p className="checkout-success__total">К оплате: {formatPrice(amount)}</p> : null}
      <p className="payment-handoff__status" role="status" aria-live="polite">
        {status === "pending"
          ? "После оплаты вернитесь в Telegram. Статус подтвердит сервер."
          : paymentLabels[status]}
      </p>
      {refreshError && status === "pending" ? (
        <p className="payment-handoff__note">Подтверждение пока не получено. Проверьте статус ещё раз чуть позже.</p>
      ) : null}
      {errorMessage ? <p className="checkout-inline-error" role="alert">{errorMessage}</p> : null}

      {status === "pending" && availablePaymentUrl ? (
        <button
          className="checkout-primary"
          onClick={() => openPaymentLink(availablePaymentUrl)}
          type="button"
        >
          Оплатить в Т-Банке
        </button>
      ) : null}
      {status === "pending" ? (
        <button className="checkout-secondary" disabled={refreshing} onClick={() => void refresh()} type="button">
          {refreshing ? "Проверяем…" : "Обновить статус"}
        </button>
      ) : null}
      {status !== "paid" && ["failed", "canceled"].includes(status) && onRetry ? (
        <button className="checkout-primary" disabled={retryBusy} onClick={onRetry} type="button">
          {retryBusy ? "Готовим оплату…" : "Попробовать оплатить ещё раз"}
        </button>
      ) : null}
      {onBack ? (
        <button className="checkout-secondary" onClick={onBack} type="button">
          Назад к заказу
        </button>
      ) : null}
      {onContinue ? (
        <button className="checkout-secondary" onClick={onContinue} type="button">
          Вернуться в каталог
        </button>
      ) : null}
    </div>
  );
}

function formatPrice(value: string): string {
  const amount = Number(value);
  return Number.isFinite(amount)
    ? new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB", maximumFractionDigits: 2 }).format(amount)
    : `${value} ₽`;
}
