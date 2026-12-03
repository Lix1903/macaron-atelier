import { useEffect, useRef, useState } from "react";
import { addCartItem, ApiError, getProductImage } from "../lib/api";
import type { Product } from "../types/api";

interface ProductCardProps {
  product: Product;
  onOpen: (productId: number) => void;
}

const rubles = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  maximumFractionDigits: 2,
});

function formatPrice(price: string): string {
  const amount = Number(price);
  return Number.isFinite(amount) ? rubles.format(amount) : `${price} ₽`;
}

const localProductVisuals: Record<string, string> = {
  "classic-6": "/products/macaron-assortment.webp",
  "gift-12": "/products/macaron-assortment.webp",
  "party-24": "/products/macaron-assortment.webp",
  pistachio: "/products/pistachio-macaron.webp",
  raspberry: "/products/raspberry-macaron.webp",
  "salted-caramel": "/products/salted-caramel-macaron.webp",
};

export function ProductCard({ product, onOpen }: ProductCardProps) {
  const artRef = useRef<HTMLDivElement>(null);
  const [isNearViewport, setIsNearViewport] = useState(false);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [cartMessage, setCartMessage] = useState("");
  const fallbackPhoto = localProductVisuals[product.slug] ?? "/products/macaron-assortment.webp";

  useEffect(() => {
    const element = artRef.current;
    if (!element || !product.image_url) return;
    if (!("IntersectionObserver" in window)) {
      setIsNearViewport(true);
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setIsNearViewport(true);
          observer.disconnect();
        }
      },
      { rootMargin: "180px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [product.image_url]);

  useEffect(() => {
    if (!product.image_url || !isNearViewport) {
      setImageUrl(null);
      return;
    }

    let objectUrl: string | null = null;
    const controller = new AbortController();
    setImageUrl(null);

    void getProductImage(product.id, product.image_url, controller.signal)
      .then((image) => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(image);
        setImageUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) setImageUrl(null);
      });

    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [isNearViewport, product.id, product.image_url]);

  const clearImage = () => {
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    setImageUrl(null);
  };

  const handleAddToCart = async () => {
    setAdding(true);
    setCartMessage("");
    try {
      await addCartItem(product.id);
      setCartMessage("Добавлено в корзину");
    } catch (error) {
      setCartMessage(
        error instanceof ApiError && error.status === 404
          ? "Этот десерт больше недоступен"
          : "Не удалось добавить. Попробуйте ещё раз.",
      );
    } finally {
      setAdding(false);
    }
  };

  return (
    <article className="product-card">
      <button
        aria-label={`Открыть карточку товара «${product.name}»`}
        className="product-card__open"
        onClick={() => onOpen(product.id)}
        type="button"
      >
        <div className="product-art" ref={artRef}>
          <img
            alt=""
            className="product-art__photo"
            decoding="async"
            loading="lazy"
            onError={imageUrl ? clearImage : undefined}
            src={imageUrl ?? fallbackPhoto}
          />
        </div>
        <span className="product-card__open-label">Подробнее</span>
      </button>

      <div className="product-card__copy">
        <h3>
          <button
            className="product-card__title-link"
            onClick={() => onOpen(product.id)}
            type="button"
          >
            {product.name}
          </button>
        </h3>
        <p>{product.description || "Нежное авторское лакомство ручной работы."}</p>
        <div className="product-card__foot">
          <span className="product-card__price">{formatPrice(product.price)}</span>
          <span className="product-card__detail">За изделие</span>
        </div>
        <button
          className="product-card__add"
          disabled={adding}
          onClick={() => void handleAddToCart()}
          type="button"
        >
          {adding ? "Добавляем…" : "В корзину"}
        </button>
        {cartMessage ? (
          <p aria-live="polite" className="product-card__cart-message" role="status">
            {cartMessage}
          </p>
        ) : null}
      </div>
    </article>
  );
}
