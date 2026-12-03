import { CatalogPage } from "../features/catalog/CatalogPage";
import { PublicPaymentReturnPage } from "../features/checkout/PublicPaymentReturnPage";
import { ShopPage } from "../features/shop/ShopPage";
import { getTelegramInitData } from "../lib/telegram";

export function App() {
  const pathname = window.location.pathname.replace(/\/+$/, "") || "/";
  if (pathname === "/shop" || pathname === "/store") {
    return <ShopPage />;
  }

  const isPaymentReturn = new URLSearchParams(window.location.search).get("payment_return") === "1";
  if (isPaymentReturn && !getTelegramInitData()) {
    return <PublicPaymentReturnPage />;
  }
  return <CatalogPage />;
}
