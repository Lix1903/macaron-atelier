---
version: alpha
name: Macaron Atelier Mini App
description: Russian-first Telegram dessert catalogue with a warm, editorial pâtisserie identity.
colors:
  primary: "#393742"
  secondary: "#77778B"
  background: "#F7F4EE"
  surface: "#FCFAF6"
  muted: "#777582"
  lavender: "#D9D5E3"
  gold: "#B59A64"
  success: "#758C75"
typography:
  sans:
    fontFamily: '"Avenir Next", Avenir, "Segoe UI", sans-serif'
  serif:
    fontFamily: 'Georgia, "Times New Roman", serif'
  script:
    fontFamily: '"Brush Script MT", "Segoe Script", cursive'
rounded:
  control: "999px"
  card: "24px"
  panel: "28px"
spacing:
  section-gap: "43px"
  page-max: "1120px"
  mobile-gutter: "17px"
components:
  category-chip:
    min-height: "41px"
    selected: "lavender-deep fill with paper text"
  product-card:
    radius: "24px"
    surface: "paper"
    image-ratio: "1.25 / 1 desktop; 1.28 / 1 mobile"
  bottom-navigation:
    surface: "paper with fine gold border"
    shape: "24px floating bar with safe-area spacing"
  cart-item:
    surface: "paper with fine gold border"
    image-ratio: "1 / 1"
  checkout-form:
    surface: "paper with fine gold border"
    radius: "24px"
  checkout-confirmation:
    price-source: "backend cart response"
    submit-lock: "disable all confirmation actions while sending"
  profile-card:
    surface: "paper with fine gold border"
    identity: "Telegram name and username are read-only"
  order-history-card:
    surface: "paper with fine gold border"
    status: "existing server OrderStatus"
  product-detail:
    layout: "large image beside editorial product copy; stacked on mobile"
    image-ratio: "1 / 1.06"
  feedback-panel:
    radius: "24px"
    surface: "translucent paper"
  catalog-entry:
    logo: "approved Guzel Desserts artwork shown unaltered"
    hero: "local 4:3 macaron-assortment photograph"
    states: "shared brand composition for loading, Telegram guidance, and retryable startup errors"
---

# Macaron Atelier Design System

## Overview

### Creative North Star

Treat the Mini App like a small, carefully composed pâtisserie window: quiet cream paper, a lavender-grey display counter, and restrained gold detailing. The approved `public/brand/guzel-desserts-logo.png` artwork leads the Home hero and remains unaltered. Blend only its outer edges into the cream canvas with a CSS mask; keep the macarons and logo type sharp. On desktop, set it beside concise supporting copy; on mobile, place the copy first and show the full 3:2 artwork below it. Use generated premium food-photo fallbacks for the demo: pistachio, raspberry, salted caramel, and a matching assorted-macaron scene for gift sets. Prefer any authenticated product photo returned by the API over a local fallback.

### Product context and register

- **Audience and primary job:** Customers browse the bakery's available desserts and their server-provided prices.
- **Target market(s) and evidence:** The brief establishes Russian-language customer-facing content; it does not specify a geographic market.
- **Locale(s) and language policy:** Russian UI and Russian currency formatting. Product names and descriptions come from the backend unchanged.
- **Usage scene:** Telegram WebView, designed mobile-first and expanded cleanly for larger screens.
- **Register:** Brand-led commerce catalogue within an app shell.
- **Memorable signature:** The approved MACARON / Guzel Desserts artwork, displayed as supplied in the Home hero.
- **Restraint:** Keep category selection, server prices, cart quantities, and total easy to scan. Use a compact persistent navigation bar and quiet controls.
- **Anti-references:** Generic Telegram chrome and dense ecommerce dashboards; neither expresses the approved pâtisserie identity.
- **Token ownership/runtime mapping:** This file mirrors the canonical CSS tokens in `src/styles/global.css`. Keep both synchronized in the same change; global CSS is the runtime source.

## Colors

Cream `#F7F4EE` is the page canvas and paper `#FCFAF6` is the card surface. Ink `#393742` carries headings and prices; muted `#777582` is supporting copy. Lavender `#D9D5E3` and lavender-deep `#77778B` signal the brand and selected category. Gold `#B59A64` is reserved for fine borders, decorative marks, and keyboard focus. Success green `#758C75` marks completed orders. Prefer borders and tonal shifts over heavy shadow. The app currently uses a light theme; system forced-colors mode restores explicit borders.

## Typography

Use the system sans stack for controls and body copy, Georgia for editorial headings and product names, and the local script fallback only for the small brand signature. The Home headline is `Macaron` with an italic lavender `с душой` line. Keep Russian text in sentence case; reserve letter spacing and uppercase for short eyebrow labels. Prices use `Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" })` and the server price remains the source value.

## Layout

The catalogue is centered at a maximum width of `1120px`, with a three-column product grid on wide screens, two columns below `780px`, and one spacious column below `540px`. On mobile use `17px` outer gutters and horizontally scrollable category buttons with at least `44px` height. The Home artwork stays proportional and uncropped; its mask fades only the outer image edge. Respect top and bottom safe areas in the Telegram WebView. Reserve product-art aspect ratio before content paints to avoid layout shifts.

## Elevation & Depth

Use paper surfaces and fine gold-tinted borders for separation. A very soft shadow may lift product cards on hover; do not use blur, glass layers, or stacked card surfaces. Keep the hero open and unboxed.

## Shapes

Category controls are pills (`999px`), cards and feedback panels use `24px`, and the public payment-return panel uses `28px`. The header monogram is circular. Fine dividers use a low-opacity gold stroke.

## Components

### Foundational visual states

Category buttons have a quiet default, a subtle hover lift, a clear lavender selected state, and a gold `:focus-visible` outline. Startup and authentication loading, Telegram guidance, and retryable startup errors share a brand-led entry composition with the approved logo, the local assortment photograph, concise shop copy, and state-specific status or action. API loading uses a small indeterminate ring and reserved skeleton geometry. Errors use an inline panel with an explicit retry action. Empty results use a calm informational panel. Reduced-motion preferences disable movement and shimmer.

### Buttons and actions

Category filters use native buttons with `aria-pressed`; retry and cart actions use quiet outlined controls. Quantity and removal controls remain native buttons with item-specific accessible names. The Home call to action scrolls to the existing catalogue view.

### Navigation and data display

The header contains the typographic brand lockup. Category filters form a horizontally scrollable, labelled navigation group. The bottom navigation stays legible above the Telegram safe area. Feature pistachio, raspberry, and salted-caramel flavors first in the unfiltered catalogue, followed by the backend's gift sets. Product cards display an authenticated backend photo when available, otherwise a local photorealistic demo visual, followed by the name, short description, authoritative API price, and restrained add-to-cart action. Product detail uses one large photograph beside an editorial title, complete backend description, price, and the server-synced quantity control. Cart lines show the server price and subtotal, remote photo or placeholder, quantity controls, and the server total. Unavailable lines use a muted surface and expose only removal.

### Forms and overlays

Checkout uses a single-column, labelled form on a paper surface. Keep validation native and specific, with server-provided totals and a separate review step before order submission. The review and success states share the editorial hierarchy and fine gold divider language; no modal overlay is used. Profile phone editing stays inline; Telegram identity is read-only. Order history and detail use paper rows with gold dividers and clear status labels.

### Iconography

There is no icon package. Use a few text glyphs only as decorative accents with `aria-hidden="true"`; never make a glyph the sole label for an action.

### Motion

Keep interaction transitions around `160–220ms`; the loading ring is indeterminate and does not communicate a fake percentage. Honor `prefers-reduced-motion`.

### Content and data visualization

Use concise, warm Russian copy. Display the backend description and server price without deriving commercial values in the browser. Load available photos from the authenticated backend image endpoint; never display or use Telegram file IDs in the browser.

## Do's and Don'ts

- **Do:** Let the approved Home artwork lead the hero and preserve real authenticated product imagery when a browser-safe image URL exists.
- **Do:** Keep filter selection, loading, empty, and error states accessible with native controls and status semantics.
- **Don't:** Treat `photo_file_id` as a URL or replace server product imagery with a local demo fallback when the real image loads.
- **Don't:** derive commercial prices in the browser or expose payment, order history, or profile data before those flows exist.
- **Don't:** send price, subtotal, or total from the checkout form; the server owns all order values.
