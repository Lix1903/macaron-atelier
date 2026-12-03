import type {
  CartItem,
  CartResponse,
  Category,
  HomeResponse,
  Product,
  ProfileResponse,
} from "../types/api";

const CART_STORAGE_KEY = "macaron-atelier-demo.cart.v1";
const PROFILE_STORAGE_KEY = "macaron-atelier-demo.profile.v1";

// Mirrors the starter catalogue in scripts/seed_catalog.py. API catalogue routes
// remain authenticated, so this fixture is used only by the local Vite demo.
export const localDemoCategories: Category[] = [
  { id: 1, slug: "sets", name: "🎁 Наборы" },
  { id: 2, slug: "single", name: "🍬 По одному" },
];

export const localDemoProducts: Product[] = [
  {
    id: 1,
    category_id: 1,
    slug: "classic-6",
    name: "Набор «Классика» — 6 шт.",
    description: "Ваниль, малина, фисташка, шоколад, лимон и солёная карамель.",
    price: "990.00",
    image_url: null,
  },
  {
    id: 2,
    category_id: 1,
    slug: "gift-12",
    name: "Подарочный набор — 12 шт.",
    description: "Двенадцать макарон в подарочной коробке с лентой. Можно добавить открытку.",
    price: "1790.00",
    image_url: null,
  },
  {
    id: 3,
    category_id: 1,
    slug: "party-24",
    name: "Набор для праздника — 24 шт.",
    description: "Ассорти для семейного праздника, офиса или небольшого события.",
    price: "3290.00",
    image_url: null,
  },
  {
    id: 4,
    category_id: 2,
    slug: "pistachio",
    name: "Фисташка",
    description: "Крем на белом шоколаде с фисташковой пастой.",
    price: "170.00",
    image_url: null,
  },
  {
    id: 5,
    category_id: 2,
    slug: "raspberry",
    name: "Малина",
    description: "Нежный крем с натуральным малиновым конфитюром.",
    price: "170.00",
    image_url: null,
  },
  {
    id: 6,
    category_id: 2,
    slug: "salted-caramel",
    name: "Солёная карамель",
    description: "Карамельный ганаш с лёгкой морской солью.",
    price: "170.00",
    image_url: null,
  },
];

export const localDemoHome: HomeResponse = {
  brand_name: "Macaron Atelier",
  categories: localDemoCategories,
  products: localDemoProducts,
};

export function isLocalDemoMode(): boolean {
  return (
    import.meta.env.DEV &&
    typeof window !== "undefined" &&
    window.location.hostname === "localhost"
  );
}

export function isLocalDemoSession(hasTelegramInitData: boolean): boolean {
  return isLocalDemoMode() && !hasTelegramInitData;
}

export function createLocalDemoApiResponse(
  path: string,
  options: { method?: string; body?: string } = {},
): Response {
  const url = new URL(path, window.location.origin);
  const method = (options.method || "GET").toUpperCase();
  const pathname = url.pathname;

  if (method === "GET" && pathname === "/api/v1/home") {
    return jsonResponse(localDemoHome);
  }
  if (method === "GET" && pathname === "/api/v1/categories") {
    return jsonResponse(localDemoCategories);
  }
  if (method === "GET" && pathname === "/api/v1/products") {
    const categoryId = Number(url.searchParams.get("category_id"));
    const products = url.searchParams.has("category_id")
      ? localDemoProducts.filter((product) => product.category_id === categoryId)
      : localDemoProducts;
    return jsonResponse(products);
  }

  const imageMatch = pathname.match(/^\/api\/v1\/products\/(\d+)\/image$/);
  if (method === "GET" && imageMatch) {
    return errorResponse(404, "No product photo is bundled with the local demo");
  }

  const productMatch = pathname.match(/^\/api\/v1\/products\/(\d+)$/);
  if (method === "GET" && productMatch) {
    const product = localDemoProducts.find((item) => item.id === Number(productMatch[1]));
    return product ? jsonResponse(product) : errorResponse(404, "Product not found");
  }

  if (pathname === "/api/v1/cart" && method === "GET") {
    return jsonResponse(getLocalDemoCart());
  }
  if (pathname === "/api/v1/cart/items" && method === "POST") {
    const productId = parseBody(options.body)?.product_id;
    if (typeof productId !== "number" || !Number.isInteger(productId)) {
      return errorResponse(422, "A valid product_id is required");
    }
    const product = localDemoProducts.find((item) => item.id === productId);
    if (!product) return errorResponse(404, "Product not found");
    const cart = readStoredCart();
    const existing = cart.find((item) => item.product_id === product.id);
    if (existing) {
      if (existing.quantity >= 99) return errorResponse(409, "Maximum cart quantity reached");
      existing.quantity += 1;
    } else {
      cart.push({ product_id: product.id, quantity: 1 });
    }
    writeStoredCart(cart);
    return jsonResponse(getLocalDemoCart());
  }

  const cartItemMatch = pathname.match(/^\/api\/v1\/cart\/items\/(\d+)$/);
  if (cartItemMatch && (method === "PATCH" || method === "DELETE")) {
    const productId = Number(cartItemMatch[1]);
    const cart = readStoredCart();
    const index = cart.findIndex((item) => item.product_id === productId);
    if (index < 0) return errorResponse(404, "Cart item not found");
    if (method === "DELETE") {
      cart.splice(index, 1);
    } else {
      const quantity = parseBody(options.body)?.quantity;
      if (typeof quantity !== "number" || !Number.isInteger(quantity) || quantity < 1 || quantity > 99) {
        return errorResponse(422, "Quantity must be between 1 and 99");
      }
      cart[index].quantity = quantity;
    }
    writeStoredCart(cart);
    return jsonResponse(getLocalDemoCart());
  }

  if (pathname === "/api/v1/me" && method === "GET") {
    return jsonResponse(getLocalDemoProfile());
  }
  if (pathname === "/api/v1/me" && method === "PATCH") {
    const phone = parseBody(options.body)?.phone;
    if (phone !== null && typeof phone !== "string") {
      return errorResponse(422, "Phone must be a string or null");
    }
    const profile = { ...getLocalDemoProfile(), phone };
    writeLocalDemoProfile(profile);
    return jsonResponse(profile);
  }

  if (pathname === "/api/v1/orders" && method === "GET") {
    return jsonResponse([]);
  }
  if (/^\/api\/v1\/orders\/\d+$/.test(pathname) && method === "GET") {
    return errorResponse(404, "Order not found in local demo");
  }

  // Keep every unsupported write local. In particular, never contact order or
  // payment endpoints (including T-Bank) from the browser demo.
  return errorResponse(403, "This action is unavailable in local demo mode");
}

function getLocalDemoCart(): CartResponse {
  const items: CartItem[] = readStoredCart().flatMap(({ product_id, quantity }) => {
    const product = localDemoProducts.find((item) => item.id === product_id);
    if (!product) return [];
    return [{
      product_id: product.id,
      name: product.name,
      quantity,
      price: product.price,
      subtotal: formatCents(priceToCents(product.price) * quantity),
      is_available: true,
      image_url: null,
    }];
  });
  const total = items.reduce((sum, item) => sum + priceToCents(item.subtotal), 0);
  return { items, total: formatCents(total) };
}

function getLocalDemoProfile(): ProfileResponse {
  try {
    const stored = window.localStorage.getItem(PROFILE_STORAGE_KEY);
    if (stored) {
      const parsed = JSON.parse(stored) as Partial<ProfileResponse>;
      return {
        first_name: "Гость",
        username: null,
        phone: typeof parsed.phone === "string" ? parsed.phone : null,
      };
    }
  } catch {
    // Storage may be unavailable in a restricted browser context.
  }
  return { first_name: "Гость", username: null, phone: null };
}

function readStoredCart(): Array<{ product_id: number; quantity: number }> {
  try {
    const stored = window.localStorage.getItem(CART_STORAGE_KEY);
    if (!stored) return [];
    const parsed = JSON.parse(stored) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.flatMap((item): Array<{ product_id: number; quantity: number }> => {
      if (typeof item !== "object" || item === null) return [];
      const candidate = item as { product_id?: unknown; quantity?: unknown };
      if (
        !Number.isInteger(candidate.product_id) ||
        !Number.isInteger(candidate.quantity) ||
        Number(candidate.quantity) < 1 ||
        Number(candidate.quantity) > 99 ||
        !localDemoProducts.some((product) => product.id === candidate.product_id)
      ) {
        return [];
      }
      return [{ product_id: Number(candidate.product_id), quantity: Number(candidate.quantity) }];
    });
  } catch {
    return [];
  }
}

function writeStoredCart(cart: Array<{ product_id: number; quantity: number }>): void {
  try {
    window.localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(cart));
  } catch {
    // The current page still works when browser storage is unavailable.
  }
}

function writeLocalDemoProfile(profile: ProfileResponse): void {
  try {
    window.localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(profile));
  } catch {
    // The current page still works when browser storage is unavailable.
  }
}

function parseBody(body: string | undefined): Record<string, unknown> | null {
  if (!body) return null;
  try {
    const parsed: unknown = JSON.parse(body);
    return typeof parsed === "object" && parsed !== null ? parsed as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

function priceToCents(value: string): number {
  return Math.round(Number(value) * 100);
}

function formatCents(cents: number): string {
  return `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
}

function jsonResponse(value: unknown): Response {
  return new Response(JSON.stringify(value), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function errorResponse(status: number, detail: string): Response {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
