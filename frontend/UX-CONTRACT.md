# Mini App catalogue UX contract

## Identity and session

- The frontend reads only the raw `Telegram.WebApp.initData` string and posts it to `POST /api/v1/auth/telegram`.
- Never read `initDataUnsafe`, create a browser-side trust decision, or offer a local auth bypass.
- Keep the returned bearer token in module memory for the current page lifetime. Do not write it to local or session storage.
- If Telegram initData is absent, explain that the customer must open the Mini App inside Telegram and do not call protected APIs, except in the local Vite demo mode below.
- Show startup and authentication loading, Telegram guidance, and retryable startup failures inside the branded catalogue entry screen. Use customer-facing copy without SDK, initData, or authorization terminology; show a Telegram store link only when `VITE_TELEGRAM_STORE_URL` is configured.
- On an API `401`, clear the in-memory token, re-authenticate from current raw initData, and retry the request once.

## Local demo mode

- Enable the demo only when `import.meta.env.DEV` is true, the browser hostname is exactly `localhost`, and Telegram initData is absent.
- Use the local fixture matching `scripts/seed_catalog.py`; keep the demo cart and profile phone in browser localStorage only.
- Do not send demo requests to protected backend routes. In particular, block order creation and every payment endpoint so no admin notification, T-Bank request, or database write can happen from demo mode.
- Production builds and Telegram sessions continue to use the existing Telegram authentication and backend data flow.

## Catalogue data

- Load `/api/v1/home` and `/api/v1/categories` after auth. Load products through `/api/v1/products`; send `category_id` when a category is selected.
- The backend owns visibility, category membership, and price. Do not reimplement catalog filtering against unfiltered data or calculate product prices.
- Product cards show name, description, and price from the response. The API exposes only a backend `image_url`, never the Telegram `photo_file_id`. Fetch the image endpoint with the in-memory bearer token and use a revocable object URL; keep the placeholder if the image is absent or cannot load.
- Support startup and product loading, endpoint failures with an explicit retry, empty catalog, and empty category results.
- Cancel obsolete product list requests when the selected category changes and ignore any late response.
- Open a separate detail screen from a product image or name. Load all product fields from `GET /api/v1/products/{product_id}` and render a not-found state when the public product endpoint returns 404.
- On the detail screen, load the existing cart to show the current server quantity. After add, plus, or minus, reload the cart and display the quantity returned by the backend.
- Keep the detail image large and fetch it through the existing authenticated image endpoint. The detail screen retains the bottom navigation and provides an explicit return-to-catalog action.

## Cart

- Load the cart only from authenticated `GET /api/v1/cart`; the backend is authoritative for line prices, subtotals, availability, and total.
- Send only `product_id` when adding a product and a target `quantity` when updating it. Never send a browser-calculated price or total.
- After each cart mutation, reload the cart from the server. Do not optimistically calculate or present a new total.
- Unavailable lines remain visible, do not contribute to the server total, and expose only the remove action.
- Product and cart photos use the authenticated backend image endpoint and a revocable object URL. Never use Telegram file IDs as browser URLs.
- The bottom navigation contains Home, Catalogue, Cart, and Profile. Checkout remains inside the Cart tab; order history and details remain inside Profile.

## Checkout

- Start checkout from the cart only when every line is available. The checkout screen fetches the latest server cart before showing the review step.
- Collect name, phone, delivery address, and optional comment. Do not send product prices, subtotals, totals, or Telegram identifiers.
- Show a separate order review with cart lines and the server total before the customer confirms. Disable submission while the request is in flight.
- Submit only the checkout fields to `POST /api/v1/orders`. The backend rechecks availability, snapshots current product names and prices, creates the order transactionally, clears the cart after success, and writes its admin notification to a PostgreSQL outbox in the same transaction. The API response does not wait for Telegram; an API worker retries pending notifications with bounded backoff.
- On success, show the order number and server total. If the server reports unavailable products, name the affected products and return the customer to the cart so they can remove them. Never clear the cart or create a partial order on this error.
- Bound the order request to 15 seconds. On timeout, network failure, or server error, the outcome is unknown: keep the entered details, do not retry automatically, and tell the customer to check “Мои заказы” before trying again. If a manual repeat receives an empty-cart conflict, direct the customer to their order history because a prior request may already have created the order.
- Treat a repeated confirmation after the cart has been consumed as an empty-cart conflict; do not resubmit automatically. Keep retry available for other errors without losing entered details.

## Payment

- Start payment only from the saved order using authenticated `POST /api/v1/orders/{order_id}/payment`. The server owns payment state, amount, and provider identifiers; never send or accept a frontend payment status or amount as authoritative.
- After the payment URL is returned, show a handoff screen with a user-clicked “Оплатить в Т-Банке” button. Call Telegram `WebApp.openLink` synchronously from that click; do not put the bank form in an iframe.
- If the latest attempt is pending, check it once through backend GetState before reusing its payment URL. After a failed or canceled attempt, request a new attempt and never reuse the old URL. A successful order has no new payment action.
- On Telegram `activated` or browser visibility resume, make one explicit server status refresh, then reload the order. Do not poll continuously. Display pending as “Проверяем оплату…” and only display paid when the server order response says paid.
- A public payment return URL without Telegram `initData` shows only “Оплата обрабатывается. Вернитесь в Telegram.” and makes no protected API request. Never add bearer tokens or payment secrets to success/failure URLs.
- Provide a manual status refresh for a pending attempt. `GET /api/v1/orders/{order_id}/payment/status` may check the latest attempt with backend-only T-Bank GetState, then the screen reloads `GET /api/v1/orders/{order_id}`. The signed webhook remains primary; frontend status is never trusted.
- The configured terminal must use one-stage payment. The client does not set `PayType` or call `Confirm`; `AUTHORIZED` alone remains pending.

## Profile and order history

- Load profile details from authenticated `GET /api/v1/me`. Show the Telegram first name and username as read-only identity fields; show the existing phone when available.
- The profile may update only the existing `User.phone` value through `PATCH /api/v1/me`. Do not allow edits to Telegram identity or create client name/address fields.
- Load the current user's history from paginated `GET /api/v1/orders`. The server returns newest orders first; show number, date, server total, and the existing order status.
- Open order details through `GET /api/v1/orders/{order_id}`. The API scopes the lookup to the authenticated user and returns saved item name/price snapshots, quantities, line subtotals, stored order total, status, and checkout details.
- Keep profile, history, and detail inside the Profile tab so the shared bottom navigation remains visible. Provide a back action from detail to history and from history to profile.
- Support loading, retryable errors, and an empty order history. A missing or foreign order uses the same not-found state.

## Interaction and accessibility

- Category filters remain native buttons and expose selection with `aria-pressed`.
- Keep keyboard focus visible, announce loading and errors with status semantics, and preserve the layout while remote content loads.
- Respect Telegram device safe areas, narrow phone widths, reduced motion, and forced-colors mode.
- Quantity and remove controls are native buttons with accessible item-specific labels. Keep pending controls disabled until the server response is refreshed.
