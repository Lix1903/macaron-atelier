interface TelegramWebApp {
  initData: string;
  ready?: () => void;
  openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
  onEvent?: (eventType: string, eventHandler: () => void) => void;
  offEvent?: (eventType: string, eventHandler: () => void) => void;
}

declare global {
  interface Window {
    Telegram?: {
      WebApp?: TelegramWebApp;
    };
  }
}

export function getTelegramInitData(): string | null {
  if (typeof window === "undefined") {
    return null;
  }

  const initData = window.Telegram?.WebApp?.initData;
  return typeof initData === "string" && initData.trim().length > 0 ? initData : null;
}

export function markTelegramAppReady(): void {
  if (typeof window !== "undefined") {
    window.Telegram?.WebApp?.ready?.();
  }
}

export function openPaymentLink(url: string): void {
  const webApp = typeof window === "undefined" ? undefined : window.Telegram?.WebApp;
  if (webApp?.openLink) {
    webApp.openLink(url, { try_instant_view: false });
    return;
  }
  window.location.assign(url);
}

export function onTelegramResume(callback: () => void): () => void {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return () => undefined;
  }

  const webApp = window.Telegram?.WebApp;
  let lastSignalAt = 0;
  let wasHidden = document.visibilityState === "hidden";

  const notifyResume = () => {
    const now = Date.now();
    if (now - lastSignalAt < 1000) return;
    lastSignalAt = now;
    callback();
  };
  const handleVisibilityChange = () => {
    if (document.visibilityState === "hidden") {
      wasHidden = true;
      return;
    }
    if (wasHidden) {
      wasHidden = false;
      notifyResume();
    }
  };

  webApp?.onEvent?.("activated", notifyResume);
  document.addEventListener("visibilitychange", handleVisibilityChange);

  return () => {
    webApp?.offEvent?.("activated", notifyResume);
    document.removeEventListener("visibilitychange", handleVisibilityChange);
  };
}
