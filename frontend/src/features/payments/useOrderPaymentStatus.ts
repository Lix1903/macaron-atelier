import { useCallback, useEffect, useRef, useState } from "react";
import { getOrder, refreshOrderPaymentStatus } from "../../lib/api";
import { onTelegramResume } from "../../lib/telegram";
import type { OrderDetail, PaymentStatus } from "../../types/api";

export function useOrderPaymentStatus(
  orderId: number,
  initialStatus: PaymentStatus,
  refreshOnMount = false,
) {
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [paymentStatus, setPaymentStatus] = useState(initialStatus);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState(false);
  const inFlight = useRef(false);
  const mounted = useRef(true);

  useEffect(() => {
    setPaymentStatus(initialStatus);
  }, [initialStatus]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    if (mounted.current) {
      setRefreshing(true);
      setRefreshError(false);
    }

    let endpointFailed = false;
    try {
      const status = await refreshOrderPaymentStatus(orderId);
      if (mounted.current) setPaymentStatus(status.payment_status);
    } catch {
      endpointFailed = true;
    }

    try {
      const latestOrder = await getOrder(orderId);
      if (mounted.current) {
        setOrder(latestOrder);
        setPaymentStatus(latestOrder.payment_status);
        setRefreshError(endpointFailed);
      }
    } catch {
      if (mounted.current) setRefreshError(true);
    } finally {
      inFlight.current = false;
      if (mounted.current) setRefreshing(false);
    }
  }, [orderId]);

  useEffect(() => {
    if (refreshOnMount) void refresh();
    return onTelegramResume(() => void refresh());
  }, [refresh, refreshOnMount]);

  return { order, paymentStatus, refresh, refreshing, refreshError };
}
