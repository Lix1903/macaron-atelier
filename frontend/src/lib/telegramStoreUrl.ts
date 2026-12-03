export function getTelegramStoreUrl(): string | null {
  const configuredUrl = import.meta.env.VITE_TELEGRAM_STORE_URL?.trim();
  if (!configuredUrl) return null;

  try {
    const url = new URL(configuredUrl);
    if (url.protocol !== "https:" || !["t.me", "www.t.me", "telegram.me"].includes(url.hostname)) {
      return null;
    }
    return url.toString();
  } catch {
    return null;
  }
}
