import type {
  CartResponse,
  Category,
  HomeResponse,
  OrderDetail,
  OrderListItem,
  OrderCreateRequest,
  OrderCreatedResponse,
  PaymentStartResponse,
  PaymentStatusResponse,
  ProfilePatchRequest,
  ProfileResponse,
  Product,
  TelegramAuthResponse,
} from "../types/api";
import { getTelegramInitData } from "./telegram";
import { createLocalDemoApiResponse, isLocalDemoSession } from "./localDemo";
import { parseOrderResponse } from "./orderOutcome.mjs";

const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();
const apiBaseUrl = (configuredBaseUrl || (import.meta.env.DEV ? "http://localhost:8000" : "")).replace(
  /\/+$/,
  "",
);

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly detail?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export class ApiTimeoutError extends Error {
  constructor() {
    super("The API request timed out");
    this.name = "ApiTimeoutError";
  }
}

const ORDER_REQUEST_TIMEOUT_MS = 15_000;

let accessToken: string | null = null;
let authenticationPromise: Promise<void> | null = null;

export async function authenticateWithTelegram(initData: string): Promise<void> {
  if (accessToken) {
    return;
  }
  if (authenticationPromise) {
    return authenticationPromise;
  }

  const pendingAuthentication = (async () => {
    const response = await fetch(`${apiBaseUrl}/api/v1/auth/telegram`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ initData }),
    });
    const data = await readJson<TelegramAuthResponse>(response);
    accessToken = data.access_token;
  })();

  authenticationPromise = pendingAuthentication;
  try {
    await pendingAuthentication;
  } finally {
    if (authenticationPromise === pendingAuthentication) {
      authenticationPromise = null;
    }
  }
}

export function getHome(signal?: AbortSignal): Promise<HomeResponse> {
  return requestJson<HomeResponse>("/api/v1/home", signal);
}

export function getCategories(signal?: AbortSignal): Promise<Category[]> {
  return requestJson<Category[]>("/api/v1/categories", signal);
}

export function getProducts(categoryId?: number | null, signal?: AbortSignal): Promise<Product[]> {
  const query = new URLSearchParams();
  if (categoryId !== undefined && categoryId !== null) {
    query.set("category_id", String(categoryId));
  }
  const suffix = query.size > 0 ? `?${query.toString()}` : "";
  return requestJson<Product[]>(`/api/v1/products${suffix}`, signal);
}

export function getProduct(productId: number, signal?: AbortSignal): Promise<Product> {
  return requestJson<Product>(`/api/v1/products/${productId}`, signal);
}

export function getCart(signal?: AbortSignal): Promise<CartResponse> {
  return requestJson<CartResponse>("/api/v1/cart", signal);
}

export function addCartItem(productId: number): Promise<CartResponse> {
  return requestJson<CartResponse>("/api/v1/cart/items", undefined, {
    method: "POST",
    body: JSON.stringify({ product_id: productId }),
  });
}

export function updateCartItem(productId: number, quantity: number): Promise<CartResponse> {
  return requestJson<CartResponse>(`/api/v1/cart/items/${productId}`, undefined, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
}

export function deleteCartItem(productId: number): Promise<CartResponse> {
  return requestJson<CartResponse>(`/api/v1/cart/items/${productId}`, undefined, {
    method: "DELETE",
  });
}

export function createOrder(data: OrderCreateRequest): Promise<OrderCreatedResponse> {
  const controller = new AbortController();
  let timeoutId: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timeoutId = setTimeout(() => {
      controller.abort();
      reject(new ApiTimeoutError());
    }, ORDER_REQUEST_TIMEOUT_MS);
  });

  const orderRequest = requestAuthorized(
    "/api/v1/orders",
    controller.signal,
    "application/json",
    {
      method: "POST",
      body: JSON.stringify(data),
    },
    false,
  ).then((response) => parseOrderResponse(response, (value) => readJson<OrderCreatedResponse>(value)));

  return Promise.race([orderRequest, timeout]).finally(() => {
    if (timeoutId !== undefined) clearTimeout(timeoutId);
  });
}

export function getMe(signal?: AbortSignal): Promise<ProfileResponse> {
  return requestJson<ProfileResponse>("/api/v1/me", signal);
}

export function updateMe(data: ProfilePatchRequest): Promise<ProfileResponse> {
  return requestJson<ProfileResponse>("/api/v1/me", undefined, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

export function getOrders(offset = 0, limit = 100, signal?: AbortSignal): Promise<OrderListItem[]> {
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) });
  return requestJson<OrderListItem[]>(`/api/v1/orders?${query.toString()}`, signal);
}

export function getOrder(orderId: number, signal?: AbortSignal): Promise<OrderDetail> {
  return requestJson<OrderDetail>(`/api/v1/orders/${orderId}`, signal);
}

export function createOrderPayment(orderId: number): Promise<PaymentStartResponse> {
  return requestJson<PaymentStartResponse>(`/api/v1/orders/${orderId}/payment`, undefined, {
    method: "POST",
  });
}

export function refreshOrderPaymentStatus(
  orderId: number,
  signal?: AbortSignal,
): Promise<PaymentStatusResponse> {
  return requestJson<PaymentStatusResponse>(`/api/v1/orders/${orderId}/payment/status`, signal);
}

export async function getProductImage(
  productId: number,
  imageUrl: string,
  signal?: AbortSignal,
): Promise<Blob> {
  const version = new URL(imageUrl, "https://macaron.invalid").searchParams.get("v");
  const versionQuery = version ? `?v=${encodeURIComponent(version)}` : "";
  const response = await requestAuthorized(
    `/api/v1/products/${productId}/image${versionQuery}`,
    signal,
    "image/*",
  );
  if (!response.ok) {
    return readJson<never>(response);
  }

  const contentType = response.headers.get("content-type");
  if (!contentType?.startsWith("image/")) {
    throw new ApiError(response.status, "API returned a non-image product file");
  }
  return response.blob();
}

async function requestJson<T>(
  path: string,
  signal?: AbortSignal,
  options: { method?: string; body?: string } = {},
): Promise<T> {
  return readJson<T>(await requestAuthorized(path, signal, "application/json", options));
}

async function requestAuthorized(
  path: string,
  signal?: AbortSignal,
  accept = "application/json",
  options: { method?: string; body?: string } = {},
  retryUnauthorized = true,
): Promise<Response> {
  const initData = getTelegramInitData();
  if (isLocalDemoSession(Boolean(initData))) {
    return createLocalDemoApiResponse(path, options);
  }

  if (!accessToken && initData) {
    await authenticateWithTelegram(initData);
  }

  let response = await fetchWithToken(path, signal, accept, options);
  if (response.status === 401 && initData && retryUnauthorized) {
    accessToken = null;
    await authenticateWithTelegram(initData);
    response = await fetchWithToken(path, signal, accept, options);
  }
  if (response.status === 401) {
    accessToken = null;
  }
  return response;
}

function fetchWithToken(
  path: string,
  signal: AbortSignal | undefined,
  accept: string,
  options: { method?: string; body?: string } = {},
): Promise<Response> {
  const headers = new Headers({ Accept: accept });
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  return fetch(`${apiBaseUrl}${path}`, {
    headers,
    signal,
    method: options.method || "GET",
    body: options.body,
  });
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    if (response.status === 401) {
      accessToken = null;
    }
    let detail: unknown;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      detail = payload.detail;
    } catch {
      detail = undefined;
    }
    throw new ApiError(response.status, `API request failed with status ${response.status}`, detail);
  }

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(response.status, "API returned an invalid response");
  }
}
