import { BrandHeader } from "../../components/BrandHeader";
import { getTelegramStoreUrl } from "../../lib/telegramStoreUrl";
import "./shop.css";

export function ShopPage() {
  const telegramStoreUrl = getTelegramStoreUrl();

  return (
    <main className="shop-shell">
      <div className="shop-container">
        <BrandHeader brandName="Macaron Atelier" />

        <section className="shop-hero" aria-labelledby="shop-title">
          <div className="shop-hero__copy">
            <p className="shop-eyebrow">Guzel Desserts · Macaron Atelier</p>
            <h1 id="shop-title">Макароны ручной работы</h1>
            <p className="shop-hero__description">
              Авторские десерты и подарочные наборы. Полный ассортимент, актуальные цены и оформление
              заказа — в Telegram Mini App.
            </p>
            {telegramStoreUrl ? (
              <a
                className="shop-button"
                href={telegramStoreUrl}
                target="_blank"
                rel="noreferrer"
              >
                Открыть магазин в Telegram
                <span aria-hidden="true">↗</span>
              </a>
            ) : (
              <p className="shop-hero__availability">
                Откройте Macaron Atelier в Telegram, чтобы посмотреть каталог, узнать актуальные цены и
                оформить заказ.
              </p>
            )}
          </div>

          <div className="shop-display" role="img" aria-label="Декоративная композиция из макарон">
            <span className="shop-display__caption">Macaron Atelier</span>
            <div className="shop-display__plate">
              <span className="shop-macaron shop-macaron--pistachio">
                <span />
              </span>
              <span className="shop-macaron shop-macaron--berry">
                <span />
              </span>
              <span className="shop-macaron shop-macaron--vanilla">
                <span />
              </span>
            </div>
            <span className="shop-display__seal" aria-hidden="true">
              M
            </span>
          </div>
        </section>

        <section className="shop-assortment" aria-labelledby="assortment-title">
          <div className="shop-assortment__heading">
            <p className="shop-eyebrow">Ассортимент</p>
            <h2 id="assortment-title">Для маленького удовольствия и большого повода</h2>
          </div>

          <div className="shop-offerings">
            <article className="shop-offering">
              <h3>Макароны по одному</h3>
              <p>Выберите вкусы из каталога и соберите свой заказ.</p>
            </article>
            <article className="shop-offering">
              <h3>Подарочные наборы</h3>
              <p>Коробки с ассорти макарон для подарка или общего стола.</p>
            </article>
          </div>
        </section>

        <section className="shop-order" aria-labelledby="shop-order-title">
          <div>
            <p className="shop-eyebrow">Заказ</p>
            <h2 id="shop-order-title">Каталог и оформление — в Telegram</h2>
          </div>
          <p>
            Ассортимент и цены загружаются из каталога магазина в Mini App. Там можно выбрать изделия,
            собрать заказ и отправить его кондитерской.
          </p>
          {telegramStoreUrl && (
            <a
              className="shop-order__link"
              href={telegramStoreUrl}
              target="_blank"
              rel="noreferrer"
            >
              Перейти к каталогу <span aria-hidden="true">↗</span>
            </a>
          )}
        </section>

        <footer className="shop-footer">
          <span>Macaron Atelier</span>
          <span>Guzel Desserts</span>
        </footer>
      </div>
    </main>
  );
}
