# AU Grocery Compare — Design Specification

**Date:** 2026-12-07
**Repository:** `luizbon/ha-au-grocery-compare`
**Marketplace Display Name:** AU Grocery Compare
**HA Integration Domain:** `au_grocery_compare`
**License:** MIT

---

## 1. Purpose & Scope

**AU Grocery Compare** is a shareable Home Assistant Marketplace (formerly HACS) custom integration with a bundled custom Lovelace dashboard card for Australian households. Users maintain a grocery shopping list inside Home Assistant, automatically compare online prices across **Woolworths**, **Coles**, and **ALDI**, see whether splitting across stores saves money versus shopping at a single chain, and switch to a dedicated **In-Store Shopping View** to follow their store list and mark items as bought while walking the aisles.

### Non-Goals
- No automated checkout, cart submission, or supermarket account login/MFA handling.
- No CAPTCHA solving, Cloudflare/Imperva/Akamai anti-bot bypass, or headless-browser evasion. All direct lookups use polite public catalog endpoints and degrade gracefully when rate-limited or blocked.
- No hardcoded user settings in automations or cards — every threshold and provider option lives in Home Assistant's Config/Options Flow.

---

## 2. Packaging & Distribution

Single public GitHub repository installable in one step via Home Assistant Marketplace:

```text
ha-au-grocery-compare/
├── hacs.json
├── README.md
├── LICENSE
├── .github/workflows/
│   ├── ci.yml                 # pytest + ruff + frontend checks
│   └── validate.yml           # Hassfest + HACS validation
├── custom_components/
│   └── au_grocery_compare/
│       ├── __init__.py
│       ├── manifest.json
│       ├── const.py
│       ├── config_flow.py
│       ├── models.py
│       ├── storage.py
│       ├── matcher.py
│       ├── optimizer.py
│       ├── coordinator.py
│       ├── todo.py
│       ├── sensor.py
│       ├── websocket_api.py
│       ├── services.yaml
│       ├── strings.json
│       ├── translations/en.json
│       ├── providers/
│       │   ├── __init__.py
│       │   ├── base.py
│       │   ├── woolworths.py
│       │   ├── coles.py
│       │   ├── aldi.py
│       │   └── byo_rest.py
│       └── frontend/
│           └── au-grocery-compare-card.js
├── tests/
│   ├── fixtures/              # Recorded/mocked JSON payloads per retailer
│   ├── test_matcher.py
│   ├── test_optimizer.py
│   ├── test_providers.py
│   ├── test_storage.py
│   ├── test_todo_and_sensors.py
│   ├── test_websocket_api.py
│   └── test_config_flow.py
└── docs/superpowers/specs/
    └── 2026-12-07-au-grocery-compare-design.md
```

The integration registers a static HTTP path (`/au_grocery_compare/au-grocery-compare-card.js`) on setup and adds the Lovelace frontend resource automatically (with version query parameter for cache busting), so Marketplace users get both the integration and the dashboard card from a single install.

---

## 3. Architecture & Module Boundaries

Each module owns one clear responsibility with explicit data contracts:

### 3.1 Data Models (`models.py`)
- `RetailerId`: enum (`woolworths`, `coles`, `aldi`).
- `ProductCandidate`: `retailer`, `product_id`, `name`, `brand`, `pack_size_text`, `price_aud`, `was_price_aud`, `on_special`, `unit_price_aud`, `unit_measure` (`kg`, `L`, `ea`), `unit_price_display`, `in_stock`, `image_url`, `product_url`, `source` (`direct` | `byo` | `cache`), `fetched_at`.
- `PinnedMatch`: normalized item query → `dict[RetailerId, str]` (pinned `product_id` per store) + last-known `ProductCandidate` snapshot.
- `GroceryItem`: `uid`, `name` (raw user text), `normalized_query`, `quantity` (default `1`), `bought` (`bool`), `bought_at`, `bought_store` (`RetailerId | None`), `matches` (`dict[RetailerId, ProductCandidate]`), `candidates` (`dict[RetailerId, list[ProductCandidate]]`), `pinned` (`dict[RetailerId, str]`), `selected_store` (`RetailerId | None` — optimizer pick or manual override).
- `ProviderHealth`: `retailer`, `status` (`ok` | `cached` | `rate_limited` | `blocked` | `disabled` | `error`), `last_success_at`, `last_error`, `source` (`direct` | `byo`).
- `BasketSummary`: `split_total_aud`, `store_totals_aud` (`dict[RetailerId, float]`), `store_matched_counts`, `total_active_items`, `unmatched_count`, `best_single_store`, `potential_savings_aud`, `by_store_buckets` (`remaining_count`, `bought_count`, `remaining_total_aud`, `bought_total_aud`).

### 3.2 Pluggable Price Providers (`providers/`)
- `PriceProvider` protocol: `async def search(query: str, postcode: str, limit: int) -> ProviderResult`.
- **Direct public adapters (`woolworths.py`, `coles.py`, `aldi.py`):**
  - Use Home Assistant's shared `aiohttp` session with polite headers, per-retailer token-bucket throttling (configurable minimum interval, default 1.5 s), and strict request timeout (default 10 s).
  - Never attempt CAPTCHA solving or bot-challenge evasion. If HTTP 403/429/challenge HTML is returned, immediately classify health as `blocked` or `rate_limited`, back off cleanly, and serve cached results if present.
  - **ALDI note:** ALDI AU publishes a subset of everyday and Special Buys items online; unmatched items cleanly show as `Not listed online` rather than erroring.
- **BYO REST / Apify provider (`byo_rest.py`):**
  - Optional user-configured HTTPS/HTTP endpoint (e.g., self-hosted fetcher on LAN/Tailscale or an Apify actor run-sync endpoint) with optional bearer token or query parameter auth.
  - Accepts a documented JSON schema (normalized list of candidates per retailer) and can be configured to cover all stores or act as fallback/override for specific stores (e.g., Coles when direct requests are blocked).
- **Cache fallback:** Successful responses are cached in `.storage` keyed by `(retailer, postcode, normalized_query)` for `cache_ttl_hours` (default 12 h). Stale cache entries up to `stale_fallback_days` (default 7 days) are served with `source="cache"` and a visible staleness badge whenever a live lookup fails.

### 3.3 Storage (`storage.py`)
- Persisted via Home Assistant's `homeassistant.helpers.storage.Store` (`au_grocery_compare.<entry_id>`, schema version `1`):
  - Shopping list items (active + bought) synced 1:1 with `todo.au_grocery_list`.
  - Pinned product mappings (persisted across shopping trips, so clearing bought items never deletes your pinned brand preferences).
  - Price search cache with timestamps and bounded entry count (LRU eviction, default 500 entries).

### 3.4 Product Matcher & Unit-Price Normalizer (`matcher.py`)
- Normalizes unit prices to comparable canonical units:
  - Weight (`g`, `100g`, `kg`) → `$/kg`
  - Volume (`mL`, `100mL`, `L`) → `$/L`
  - Count (`ea`, `pack`, `sheet`, `100 sheets`) → `$/ea` (or `$/100 sheets`)
- Selection priority per `(item, retailer)`:
  1. **Pinned `product_id`** if present in candidates (or cached snapshot if temporarily unavailable).
  2. **Deterministic relevance score** combining normalized token overlap, exact pack-size/unit match (e.g. `"2L"`, `"500g"`), and stock availability, breaking ties by lower unit price (or pack price per user setting).
- Keeps top `N` candidates (default `5`, configurable) per store so the user can swap with one tap.

### 3.5 Basket Optimizer (`optimizer.py`)
- For each **unbought** item, honors any manual `selected_store` override first; otherwise assigns the cheapest enabled retailer using the configured ranking metric (`unit_price` when canonical units match across stores, falling back to `pack_price` when units differ; or always `pack_price` when selected in Options Flow).
- Computes:
  - **Split-store total** across cheapest picks (multiplied by item `quantity`).
  - **Single-store totals** for Woolworths, Coles, and ALDI individually, together with coverage counts (e.g., `12/14 matched`).
  - **Potential savings** comparing split-store total against the cheapest complete single store (or highest-coverage comparable single store, labeled clearly when coverage differs).
  - **Per-store in-store shopping metrics:** remaining items, bought items, remaining AUD subtotal, and bought AUD subtotal.

### 3.6 Coordinator (`coordinator.py`)
- Coordinates debounced lookups when items are added or edited (prevents burst requests when adding several items quickly).
- Runs periodic background refreshes honoring `cache_ttl_hours` (never re-fetching fresh cache entries).
- Executes retailer lookups concurrently via `asyncio.gather(..., return_exceptions=True)` so one slow or blocked retailer never stalls the others.

---

## 4. Home Assistant Entities, WebSocket API & Services

### 4.1 Entities
- **Todo list:** `todo.au_grocery_list` (`AU Grocery List`) — supports add, rename, check/uncheck (marks item bought/unbought), delete, and clear completed. Works natively with HA Assist voice commands, mobile widgets, and automations.
- **Sensors:**
  - `sensor.au_grocery_split_total` (`AUD`, state class `measurement`)
  - `sensor.au_grocery_woolworths_total` (`AUD`)
  - `sensor.au_grocery_coles_total` (`AUD`)
  - `sensor.au_grocery_aldi_total` (`AUD`)
  - `sensor.au_grocery_potential_savings` (`AUD`)
  - `sensor.au_grocery_provider_status` (`ok` / `degraded` / `cached`, with per-store status attributes — no bloated candidate JSON in entity attributes).

### 4.2 WebSocket API (`websocket_api.py`)
Used by the custom card for fast, reactive UI updates without exceeding HA's 16 KB state attribute limit:
- `au_grocery_compare/subscribe` — live subscription pushing normalized items, candidates, basket summary, and provider health whenever state changes.
- `au_grocery_compare/add_item` — `{name, quantity?}` → adds to list & triggers lookup.
- `au_grocery_compare/update_item` — `{uid, name?, quantity?, selected_store?}`.
- `au_grocery_compare/toggle_bought` — `{uid, bought, bought_store?}` → marks item bought/unbought and syncs `todo` entity.
- `au_grocery_compare/remove_item` — `{uid}`.
- `au_grocery_compare/clear_bought` — `{store?}` → removes bought items (all or for one store) while keeping pinned SKU preferences intact.
- `au_grocery_compare/select_candidate` — `{uid, retailer, product_id, pin: bool}` → swaps candidate for this trip and optionally saves as permanent pin.
- `au_grocery_compare/unpin_match` — `{normalized_query, retailer}`.
- `au_grocery_compare/refresh` — `{uid?, force?: bool}` → re-fetches prices for one item or the whole list.

### 4.3 HA Services (`services.yaml`)
- `au_grocery_compare.refresh_prices` (optional `force: true`)
- `au_grocery_compare.clear_bought`
- `au_grocery_compare.pin_product`

### 4.4 Config Flow & Options Flow (`config_flow.py`)
All configuration lives in HA Settings → Devices & Services → AU Grocery Compare (never on the main card):
- **Initial setup:** List name (default `AU Grocery List`), AU Postcode (4 digits), enabled stores (`Woolworths`, `Coles`, `ALDI`).
- **Options Flow (adjustable anytime):**
  - Enabled stores & postcode
  - Ranking mode: `unit_price` (default) or `pack_price`
  - Price cache TTL hours (default `12`, range `1–72`)
  - Max candidates per store (default `5`, range `3–10`)
  - Direct lookup request throttle seconds (default `1.5`)
  - Optional BYO REST / Apify provider: enable toggle, endpoint URL, auth header/token (masked), stores handled by BYO (`none` / `fallback` / `override` per store).

---

## 5. Custom Dashboard Card UX (`au-grocery-compare-card.js`)

App-like, clean, touch-friendly design following Home Assistant's automatic light/dark theme tokens (`--card-background-color`, `--primary-text-color`, `--divider-color`, etc.) with clear store accent colors (Woolworths green, Coles red, ALDI blue):

1. **Top Quick-Add & Basket Bar:**
   - Single input to add an item (`+ Add item, e.g. full cream milk 2L`) + refresh icon + subtle provider health dot (tap for per-store freshness/errors).
   - Compact **Basket Summary strip** showing **Split Total** + **Save $X.XX** pill alongside **Woolworths / Coles / ALDI** single-store totals.
2. **Three Mode Tabs:**
   - **Shop (In-Store View):**
     - Store filter pills (`All`, `Woolworths`, `Coles`, `ALDI`) so when walking into a store you tap that store and see only its checklist.
     - Progress header: `X / Y in basket · $AA.AA in trolley · $BB.BB left`.
     - Large, thumb-friendly rows: checkbox, item name + matched product/pack size, quantity badge, price + special tag, subtle tap-to-swap icon if you grab a different size in-aisle.
     - Tapping an item marks it **Bought** (syncs to `todo` entity) and moves it cleanly into a collapsible **In Basket** section at the bottom with one-tap undo.
     - **"Clear bought"** button for post-checkout reset (for current store or all stores).
   - **By Store (Planning View):**
     - Grouped buckets (`Woolworths`, `Coles`, `ALDI`, `Unmatched`) showing each item's winning price, unit price, and delta vs runner-up store; tap any item to inspect all 3 stores or override which store to buy it at.
   - **Compare (Price Matrix View):**
     - Item-by-item comparison showing matched product, pack price, unit price, and special badge across enabled stores with the winner highlighted.
     - Tapping any store cell opens the **Swap & Pin Bottom Sheet / Modal** listing the top candidates (thumbnail, name, size, price, unit price, special badge) with **"Use this trip"** and **"Pin for future lists"** actions.

---

## 6. Error Handling, Security & Privacy

- **Zero credential leakage:** BYO tokens are stored in HA config entry options, redacted in diagnostics/logs, and never sent to the frontend WebSocket payload.
- **SSRF / URL safety:** BYO endpoint URLs are validated (`http://` or `https://` only) in Config/Options Flow.
- **Resilience:** Retailer timeouts, schema drift, or 403/429 responses never crash the coordinator or block the shopping list; the list remains fully usable offline with cached prices or unmatched entries.
- **No unsolicited notifications:** The integration does not send phone notifications.

---

## 7. Verification & Testing Strategy

1. **Unit & Integration Tests (`pytest`):**
   - Unit-price normalization (`g`/`kg`/`mL`/`L`/`ea`), pack-size parsing, and token matching accuracy.
   - Basket optimizer math (split total, single-store totals, partial coverage handling, quantity multiplication, bought vs remaining subtotals).
   - Provider adapters against recorded realistic JSON fixtures + simulated HTTP 403/429/timeout fallback to cache + BYO REST provider parsing.
   - HA `todo` entity synchronization, sensor updates, WebSocket commands, pinning persistence across restarts, and Config/Options Flow validation.
2. **CI & Marketplace Validation:**
   - GitHub Actions running `pytest`, `ruff`, Home Assistant `hassfest`, and `hacs/action` validation.
3. **Live Home Assistant Verification:**
   - Install onto `homeassistant.lan` (via Marketplace custom repository once public repo is created, with backup first), test live price lookups, add/swap/pin items, walk through the **Shop** in-store mode marking items bought and clearing bought items, and verify light/dark dashboard rendering.
