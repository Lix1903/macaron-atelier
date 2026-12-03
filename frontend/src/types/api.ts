export interface Category {
  id: number;
  slug: string;
  name: string;
}

export interface Product {
  id: number;
  category_id: number;
  slug: string;
  name: string;
  description: string;
  price: string;
  image_url: string | null;
}

export interface CartItem {
  product_id: number;
  name: string;
  quantity: number;
  price: string;
  subtotal: string;
  is_available: boolean;
  image_url: string | null;
}

export interface CartResponse {
  items: CartItem[];
  total: string;
}

export interface OrderCreateRequest {
  customer_name: string;
  customer_phone: string;
  delivery_address: string;
  comment: string | null;
}

export interface OrderCreatedResponse {
  id: number;
  total: string;
  payment_status: PaymentStatus;
  can_pay: boolean;
}

export type OrderStatus = "new" | "confirmed" | "in_progress" | "completed" | "cancelled";
export type PaymentStatus = "pending" | "paid" | "failed" | "canceled" | "refunded";

export interface PaymentStartResponse {
  payment_url: string | null;
  payment_status: PaymentStatus;
}

export interface PaymentStatusResponse {
  order_id: number;
  payment_status: PaymentStatus;
}

export interface ProfileResponse {
  first_name: string;
  username: string | null;
  phone: string | null;
}

export interface ProfilePatchRequest {
  phone: string | null;
}

export interface OrderListItem {
  id: number;
  created_at: string;
  total: string;
  status: OrderStatus;
}

export interface OrderItemDetail {
  name: string;
  quantity: number;
  unit_price: string;
  subtotal: string;
}

export interface OrderDetail extends OrderListItem {
  customer_name: string;
  customer_phone: string;
  delivery_address: string;
  comment: string | null;
  items: OrderItemDetail[];
  payment_status: PaymentStatus;
  can_pay: boolean;
  payment_url: string | null;
}

export interface HomeResponse {
  brand_name: string;
  categories: Category[];
  products: Product[];
}

export interface TelegramAuthResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: {
    id: number;
    telegram_id: number;
    username: string | null;
    first_name: string;
  };
}
