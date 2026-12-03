# REST API

## Общие правила

Базовый префикс: /api/v1. Запросы и ответы пользовательских методов используют JSON, если в описании не указано иное.

Для методов с Bearer авторизацией передавайте заголовок Authorization: Bearer <access_token>. Токен выдается методом POST /auth/telegram. Доступ к данным ограничен текущим пользователем. Не требуют пользовательского токена только GET /health, POST /auth/telegram и webhook Т-Банк; webhook проверяет подпись платежной системы.

FastAPI предоставляет OpenAPI и Swagger UI по /docs при локальном запуске.

## Сводная таблица

| Метод и путь | Доступ | Назначение | Ответ и основные ошибки |
|---|---|---|---|
| GET /health | Публичный | Проверка доступности API | 200 с объектом status; ошибки валидации не ожидаются |
| POST /auth/telegram | Telegram initData | Проверка Telegram пользователя и создание API-сессии | 200 TelegramAuthResponse; 401 для неверных или просроченных данных; 422 для схемы |
| GET /home | Bearer | Бренд, категории и товары главной страницы | 200 HomeResponse; 401 без сессии |
| GET /categories | Bearer | Список активных категорий | 200 CategoryResponse[]; 401 |
| GET /products | Bearer | Список доступных товаров; необязательный фильтр category_id | 200 ProductResponse[]; 401, 422 |
| GET /products/{product_id} | Bearer | Карточка доступного товара | 200 ProductResponse; 404, 401, 422 |
| GET /products/{product_id}/image | Bearer | Получение изображения товара | Бинарное изображение; 404, 502, 503, 401 |
| GET /cart | Bearer | Просмотр корзины и суммы | 200 CartResponse; 401 |
| POST /cart/items | Bearer | Добавление товара | JSON с product_id; 200 CartResponse; 404, 409, 401, 422 |
| PATCH /cart/items/{product_id} | Bearer | Изменение количества позиции | JSON с quantity; 200 CartResponse; 404, 409, 401, 422 |
| DELETE /cart/items/{product_id} | Bearer | Удаление позиции | 200 CartResponse; 404, 401, 422 |
| GET /me | Bearer | Профиль текущего пользователя | 200 ProfileResponse; 401 |
| PATCH /me | Bearer | Обновление телефона | JSON с phone; 200 ProfileResponse; 401, 422 |
| GET /orders | Bearer | Список своих заказов | 200 OrderListItemResponse[]; limit и offset; 401, 422 |
| GET /orders/{order_id} | Bearer | Детали своего заказа, позиции и платежный статус | 200 OrderDetailResponse; 404, 401, 422 |
| POST /orders | Bearer | Создание заказа из корзины | 201 OrderCreatedResponse; 409 для пустой корзины или недоступных товаров; 401, 422 |
| POST /orders/{order_id}/payment | Bearer | Создание или получение ссылки на оплату заказа | 200 PaymentStartResponse; 404, 409, 502, 503, 401, 422 |
| GET /orders/{order_id}/payment/status | Bearer | Сверка статуса платежа заказа | 200 PaymentStatusResponse; 404, 502, 503, 401, 422 |
| POST /payments/tbank/webhook | Подпись Т-Банк | Прием уведомления о платеже | 200 с текстом OK; 400, 401, 404, 503 |

FastAPI возвращает 422 для ошибок валидации. На авторизованных маршрутах отсутствие, истечение срока или неверный Bearer-токен приводит к 401.

## Форматы основных данных

### Авторизация Telegram

Запрос принимает поле initData:

~~~json
{
  "initData": "<строка Telegram Web App initData>"
}
~~~

Ответ содержит access_token, token_type, expires_in и объект user с полями id, telegram_id, username и first_name.

### Товары и корзина

ProductResponse содержит идентификаторы и slug категории/товара, имя, описание, цену и URL изображения. Корзина возвращает позиции с количеством, ценой, суммой позиции и признаком доступности, а также общий итог.

product_id должен быть положительным. Количество позиции ограничено диапазоном от 1 до 99.

### Профиль

Профиль содержит first_name, username и phone. Telegram identity поля обновлять нельзя; PATCH /me принимает телефон длиной от 5 до 32 символов.

### Заказ

Тело POST /orders:

~~~json
{
  "customer_name": "Имя покупателя",
  "customer_phone": "+70000000000",
  "delivery_address": "Адрес доставки",
  "comment": "Комментарий или null"
}
~~~

Имя имеет длину от 2 до 128 символов, телефон — от 5 до 32, адрес — не короче 2 символов. Заказ создается из серверной корзины, доступность и цена проверяются backend.

Ответ OrderCreatedResponse содержит идентификатор, сумму, статус платежа и признак can_pay. Список заказов принимает limit от 1 до установленного в репозитории максимума и offset не меньше 0.

### Платеж

PaymentStartResponse содержит payment_url (может быть null) и payment_status. Endpoint статуса возвращает order_id и payment_status. Статусы: pending, paid, failed, canceled, refunded.

Webhook принимает поля уведомления Т-Банк. Backend проверяет подпись, соответствие платежа заказу и сумму; при успехе отвечает текстом OK. Пользовательский Bearer-токен для webhook не используется.

## Ограничения доступа

- Каталог, корзина, профиль, заказы и платежные методы требуют Bearer-токен.
- Заказ и его платеж доступны только владельцу.
- Картинка товара отдается через защищенный маршрут API.
- Webhook Т-Банк проверяется по подписи провайдера.
- GET /health не раскрывает данные пользователя.
