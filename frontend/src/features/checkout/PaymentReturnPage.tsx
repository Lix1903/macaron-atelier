import { useState } from "react";
import { ApiError, createOrderPayment } from "../../lib/api";
import type { PaymentStartResponse } from "../../types/api";
import { PaymentHandoff } from "../payments/PaymentHandoff";

export function PaymentReturnPage({ orderId, onContinue }: { orderId: number; onContinue: () => void }) {
  const [payment, setPayment] = useState<PaymentStartResponse | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [paymentBusy, setPaymentBusy] = useState(false);
  const [paymentError, setPaymentError] = useState("");

  const retryPayment = async () => {
    if (paymentBusy) return;
    setPaymentBusy(true);
    setPaymentError("");
    try {
      const result = await createOrderPayment(orderId);
      setPayment(result);
      setAttempt((current) => current + 1);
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

  return (
    <section className="checkout-section" aria-label="Статус оплаты">
      <PaymentHandoff
        key={attempt}
        errorMessage={paymentError}
        initialStatus={payment?.payment_status ?? "pending"}
        onContinue={onContinue}
        onRetry={() => void retryPayment()}
        paymentUrl={payment?.payment_url ?? null}
        refreshOnMount
        returning
        retryBusy={paymentBusy}
        orderId={orderId}
      />
    </section>
  );
}
