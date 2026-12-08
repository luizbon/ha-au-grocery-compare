# AU Grocery Compare for Home Assistant

Compare Australian supermarket prices across **Woolworths**, **Coles**, and **ALDI** directly inside Home Assistant — calculate whether splitting your shop saves money, pin your preferred brands, and switch to a touch-friendly **In-Store Shopping View** while walking the aisles.

One Home Assistant Marketplace (formerly HACS) install gives you **both** the custom integration (`au_grocery_compare`) and the bundled, zero-build Lovelace dashboard card (`au-grocery-compare-card`).

---

## Disclaimer (Unofficial Public Catalog Lookups)

> **Important:** Woolworths, Coles, and ALDI Australia do **not** provide an official public consumer pricing API.
>
> - This integration uses polite, throttled requests against public catalog endpoints and **never** attempts CAPTCHA solving, Cloudflare/Imperva/Akamai anti-bot evasion, account login, or automated checkout.
> - Because supermarkets change endpoints or apply bot protection (such as HTTP `403` / `429`), direct lookups may occasionally be blocked or rate-limited. When that happens, AU Grocery Compare reports provider status cleanly (`blocked` / `rate_limited`), backs off, and falls back to cached prices (up to 7 days) or your optional **BYO REST / Apify** endpoint.
> - ALDI AU only lists a subset of everyday and Special Buys items online; items absent from ALDI's catalog cleanly display as **Not listed online**.

### Direct Provider Status & Postcode Behavior

| Retailer | Direct Lookup Status | Pricing Scope | Notes |
|----------|----------------------|---------------|-------|
| **ALDI AU** | Works directly (`api.aldi.com.au/v3/product-search`) | **National** | Returns live AUD prices, unit prices, pack sizes, and images for ALDI's online walk-in catalog. Postcode is not used by ALDI's walk-in search API. |
| **Coles AU** | Works directly when unchallenged (`coles.com.au/search/products` SSR) | **National** (default catalog) | Parses embedded Next.js product JSON politely. Rapid or datacenter requests may trigger an Imperva challenge, which cleanly reports `blocked` and falls back to cache or optional **BYO REST / Apify**. |
| **Woolworths AU** | Typically **blocked** (`HTTP 403` Akamai edge) on non-browser HTTP clients | **Postcode** | Sends configured postcode, never attempts Akamai evasion, and reports `blocked` cleanly. Enable native **Apify** (recommended, free tier works with `Woolworths only` routing) or **Custom REST** in Options Flow for live Woolworths prices. |
| **Apify (Native)** | First-class Apify API v2 `run-sync-get-dataset-items` client | **Postcode** | Paste your Apify API token straight into Options Flow — no external wrapper server needed. Defaults to `Woolworths only` routing so ALDI & Coles stay free and direct. |
| **Custom REST (BYO)** | User-controlled HTTP/HTTPS endpoint | **Postcode** | Receives `query`, `postcode`, `retailer`, and `limit` on every request; supports `Woolworths only`, `Blocked fallback`, or `All enabled stores` routing. |

---

## Features

- **1-Step Marketplace Install:** Automatically registers `/au_grocery_compare/au-grocery-compare-card.js` and adds the Lovelace module resource when running in storage mode.
- **Native Todo List Sync (`todo.au_grocery_list`):** Works seamlessly with Home Assistant Assist voice commands ("Add full cream milk 2L to AU Grocery List"), mobile widgets, and automations.
- **Canonical Unit-Price Normalization:** Normalizes `g`/`100g`/`kg` → `$/kg`, `mL`/`100mL`/`L` → `$/L`, `ea`/`pack` → `$/ea`, and `sheets` → `$/100 sheets` for fair cross-store comparison.
- **Basket Optimizer & Sensors:** Computes split-store total, Woolworths/Coles/ALDI single-store totals (with coverage counts), potential savings, and per-store trolley progress.
- **Store Options on the Card:** A ⚙ pop-up sheet for supermarkets, postcode, ranking, discounts and monthly vouchers.
- **Lookup As You Type:** Relevance-ranked, store-balanced product suggestions from ALDI and Coles under the quick-add box (with keyboard navigation and an explicit free-text compare option); never uses Apify credits.
- **Swap & Pin Across Trips:** Tap any store cell or Shop row comparison hint to open the multi-store **Swap & Pin** sheet, switch between Woolworths, Coles, and ALDI tabs, and either **"Use this trip"** or **"Pin for future lists"**. Clearing bought items after checkout preserves your pinned brand preferences.
- **Automatic Light & Dark Theme:** Styled with native Home Assistant CSS theme tokens plus Woolworths green, Coles red, and ALDI blue accents.

---

## Dashboard Card Views

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ AU Grocery Compare                                    ● Live  [⚙] [↻] │
│ [ + Add item, e.g. full cream milk 2L                        ]  [ Add ] │
├───────────────────────────┬──────────────┬──────────────┬───────────────┤
│ SPLIT BASKET    $24.49    │ ● Woolies    │ ● Coles      │ ● ALDI        │
│ [ Save $3.20 vs Coles ]   │   $28.10     │   $27.69     │   $19.40      │
│                           │   6/6 match  │   6/6 match  │   4/6 match   │
├───────────────────────────┴──────────────┴──────────────┴───────────────┤
│         [  Shop  ]          [  By Store  ]          [  Compare  ]       │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1. Shop (In-Store Checklist)
- Store filter pills (`All`, `Woolworths`, `Coles`, `ALDI`) with live remaining item counts.
- Progress bar & header: `3 / 8 in basket · $14.20 in trolley · $22.40 left`.
- Large thumb-friendly rows with 44×44 touch checkboxes synced 1:1 with `todo.au_grocery_list`, quantity stepper (`− 1 +`), special/half-price tags, and quick swap icon.
- Collapsible **In Basket** section with one-tap undo and **Clear bought** reset (preserves pinned SKUs).

### 2. By Store (Planning View)
- Groups active items into **Woolworths**, **Coles**, **ALDI**, and **Unmatched** buckets with bucket subtotals.
- Shows runner-up savings delta (for example, `−$0.40 vs Coles`) and one-tap store override pills (`Woolies`, `Coles`, `ALDI`, `Auto`).

### 3. Compare (Price Matrix + Swap & Pin Sheet)
- Side-by-side matrix displaying pack price, was-price, canonical unit price, `HALF PRICE` / `SPECIAL` badge, `Cached` badge, `PIN` indicator, and winning store highlight.
- Tapping any store cell opens the **Swap & Pin** sheet to switch product for this trip or pin your preferred SKU permanently.

---

## Installation (Home Assistant Marketplace / HACS)

1. Open **HACS / Home Assistant Marketplace** in Home Assistant.
2. Open the three-dot menu → **Custom repositories**.
3. Add repository URL: `https://github.com/luizbon/ha-au-grocery-compare` with category **Integration**.
4. Search for **AU Grocery Compare** and click **Download**.
5. **Restart Home Assistant**.
6. Go to **Settings → Devices & Services → Add Integration → AU Grocery Compare**.
7. Enter your list name (default `AU Grocery List`), 4-digit Australian postcode (for example `2000`), and enabled supermarkets.
8. Add the card to any Lovelace dashboard:
   - Click **Edit Dashboard → Add Card** and search for **AU Grocery Compare**, or use YAML:

```yaml
type: custom:au-grocery-compare-card
title: AU Grocery Compare
```

*(If your dashboard uses YAML resource mode rather than storage mode, manually add `/au_grocery_compare/au-grocery-compare-card.js?v=0.3.1` as a JavaScript module resource.)*

---

## Card Store Options (⚙)

Tap the **⚙ Store Options** button in the card header to open a pop-up sheet for the everyday settings. The main card stays uncluttered. Saving applies at once: totals recalculate and every open dashboard updates, with no reload.

| Setting | Default | Range / Values | Description |
|---------|---------|----------------|-------------|
| **Enabled supermarkets** | Woolworths, Coles, ALDI | At least one | Chains included in lookups and basket optimization |
| **Postcode** | `2000` | 4 digits | Used for store pricing and cache partitioning |
| **Compare by** | Unit price | Unit price / Pack price | Compare by canonical unit price (when units match) or pack price |
| **Discounts & monthly vouchers** | 0% | Per store, see below | Collapsible section for each supermarket |

Only Home Assistant administrators see the button and can save. Changing the postcode or enabling a store re-checks the items on your list; other changes recalculate from prices already held.

**Upgrading from v0.2.0:** nothing to do. Stores, postcode, ranking, discounts and vouchers are read from the same saved options and appear in the sheet. A new list still asks for its postcode and stores during setup.

## Lookup As You Type

Type at least three characters in the quick-add box and, after a short pause, relevance-ranked and store-balanced products appear underneath with store, pack size, price after your always-on discount, unit price and specials.

- **Tap a suggestion** (or navigate with **ArrowUp / ArrowDown** and press **Enter**) to add it. That product is shown for its store straight away, and competing stores are searched progressively using a clean, store-agnostic query (stripping private-label branding while keeping the pack size). The choice applies to that list item only; use **Pin for future lists** to make it permanent.
- **Press Enter, Add, or select `Add "<your text>" (compare all stores)`** to add free text. **Escape** or tapping elsewhere closes the list.
- **Typeahead uses native direct stores only (ALDI and Coles), so it never consumes Apify credits** or calls your Custom REST endpoint. Woolworths compares after adding. Fresh suggestion results are reused when you add the item, avoiding duplicate requests.
- Results are cached for the price cache TTL and requests are throttled per retailer. A store that blocks or rate-limits is left alone for a minute while the other still answers.

Tapping a suggestion then runs the normal lookup for the new item, which uses your external provider for the stores it is routed to, exactly as adding typed text does.

## Providers & Caching (Integration Options)

API tokens and provider settings stay in Home Assistant and are never sent to the card. Open **Settings → Devices & Services → AU Grocery Compare → Configure**.

| Option | Default | Range / Values | Description |
|--------|---------|----------------|-------------|
| **Price cache TTL (hours)** | `12` | `1–72` | Duration before cached search results are re-fetched |
| **Candidates kept per store** | `5` | `3–10` | Top candidates retained for one-tap Swap & Pin |
| **Direct lookup throttle (s)** | `1.5` | `0.5–10.0` | Minimum polite delay between requests per retailer |
| **External price provider** | `disabled` | `disabled` / `apify` / `custom_rest` | Choose native Apify API v2 or a self-hosted Custom REST endpoint |
| **External provider store routing** | `woolworths_only` | `woolworths_only` / `blocked_fallback` / `all_enabled` | Keep ALDI & Coles free/direct (`woolworths_only`), auto-fallback only when blocked (`blocked_fallback`), or route all stores |
| **External provider timeout (s)** | `35` | `10–90` | Separate timeout for Apify actor runs and Custom REST calls |
| **Apify Actor ID** | `serenido~au-supermarket-prices` | `owner~actor-name` | Any compatible AU supermarket Apify actor (`owner/actor` is normalized to `owner~actor`) |
| **Custom REST endpoint URL** | *(empty)* | `http://` or `https://` | Used when **External price provider** is `custom_rest` |
| **Apify / Custom REST API token** | *(empty)* | Masked secret | Sent only via `Authorization: Bearer` header; leave blank on save to keep existing token |

### Store Discounts & Monthly Big-List Optimizer

Set discounts separately for Woolworths, Coles, and ALDI in the card's **⚙ Store Options** sheet. Both percentages start at **0% (disabled)**.

| Setting per store | Default | How it works |
|-------------------|---------|--------------|
| Always-on discount | 0% | 0–50% in 0.5-point increments. Changes the pack and unit prices used for ranking and totals. |
| Monthly voucher discount | 0% | 0–50% in 0.5-point increments. Available once per reset period. |
| Monthly voucher savings cap | $50 | Maximum voucher savings in AUD. Enter 0 for no cap. |
| Minimum matched basket | $150 | The store's matched subtotal after its always-on discount must reach this amount for a recommendation. |
| Minimum voucher savings | $10 | The estimated voucher savings must reach this amount for a recommendation. |
| Monthly reset day | 1 | Day 1–28 in Home Assistant's local time zone. |

For example, a store's 5% always-on discount takes a $200 matched basket to $190. A 10% monthly voucher capped at $15 then takes it to $175. If the same items cost $179 when split across stores, the banner shows $15 in voucher savings and $4 saved compared with splitting. When the store has partial catalog coverage, the comparison uses the same matched items in both totals. A smaller basket gets a hold hint.

**Apply for this trip** includes the voucher in the split and Shop estimates for items assigned to that store. Its cap is shared across remaining and bought items. Compare and the single-store summary tile show the estimate for buying the matched remaining basket at that store. Use **By Store** to change item assignments. Tap **Mark used** when you redeem the voucher. This clears the trip toggle and records its use through restarts and **Clear bought**. Open the header status popover to see the next reset date or tap **Undo used**. The next reset date restores availability automatically, and you can apply the voucher again for a new shop.

---

## Woolworths via Apify (Free Tier — No Wrapper Server Needed)

Because Woolworths blocks non-browser HTTP requests with Akamai (`HTTP 403`), AU Grocery Compare includes a native **Apify API v2** provider in Options Flow.

1. Create a free [Apify](https://apify.com/) account and copy your Personal API Token from **Apify Console → Settings → Integrations**.
2. In Home Assistant, open **Settings → Devices & Services → AU Grocery Compare → Configure**.
3. Set **External price provider** to **Apify (native API v2 token)**.
4. Keep **External provider store routing** on **Woolworths only** (keeps ALDI and Coles direct & free!) or choose **Blocked fallback** if you also want automatic fallback whenever Coles hits an Imperva challenge.
5. Keep the default **Apify Actor ID** (`serenido~au-supermarket-prices`) or enter any compatible AU supermarket actor ID (`owner~actor-name`), paste your **API token**, and click **Submit**.

> **Keeping Apify Free-Tier Usage Minimal:** AU Grocery Compare caches successful search results in Home Assistant `.storage` for `cache_ttl_hours` (default `12 h`, adjustable up to `72 h`). Routine refreshes skip fresh cache entries and never burn extra Apify runs unless you explicitly force a refresh. If Apify hits a monthly credit limit (`HTTP 402`), AU Grocery Compare reports `quota_exceeded` in Provider Health and falls back cleanly to cached prices (up to 7 days).

---

## Custom REST (BYO) Provider JSON Contract

When **External price provider** is set to **Custom REST endpoint** in Options Flow, AU Grocery Compare sends a polite `GET` request to your configured endpoint:

```http
GET https://your-endpoint.example/prices?query=full+cream+milk+2L&postcode=2000&retailer=coles&limit=5
Authorization: Bearer <optional-token>
Accept: application/json
```

Your endpoint may return **either** a retailer-keyed JSON object **or** a flat JSON array (such as an Apify dataset run-sync response):

### Format A — Keyed by Retailer
```json
{
  "results": {
    "coles": [
      {
        "product_id": "8150288",
        "name": "Coles Full Cream Milk 2L",
        "brand": "Coles",
        "pack_size_text": "2L",
        "price_aud": 3.10,
        "was_price_aud": 3.50,
        "on_special": true,
        "unit_price_display": "$1.55 / 1L",
        "in_stock": true,
        "image_url": "https://example.com/milk.jpg",
        "product_url": "https://www.coles.com.au/product/8150288"
      }
    ]
  }
}
```

### Format B — Flat Dataset Array (Apify-friendly)
```json
[
  {
    "retailer": "coles",
    "product_id": "8150288",
    "name": "Coles Full Cream Milk 2L",
    "brand": "Coles",
    "pack_size_text": "2L",
    "price_aud": 3.10,
    "in_stock": true
  }
]
```

> **Security:** BYO bearer tokens are stored in Home Assistant config entry options, redacted as `**REDACTED**` in diagnostics, never logged, and never sent over the WebSocket API. Endpoint URLs are validated to `http://` or `https://` only.

---

## Entities & Services

### Entities
- `todo.au_grocery_list` — 1:1 synced shopping list (`CREATE`, `UPDATE`, `DELETE`)
- `sensor.au_grocery_split_total` (`AUD`, `measurement`)
- `sensor.au_grocery_woolworths_total` (`AUD`, `measurement`)
- `sensor.au_grocery_coles_total` (`AUD`, `measurement`)
- `sensor.au_grocery_aldi_total` (`AUD`, `measurement`)
- `sensor.au_grocery_potential_savings` (`AUD`, `measurement`)
- `sensor.au_grocery_monthly_discount_opportunity` (recommended retailer ID or `none`, with estimated savings, basket totals, and the reset date when there is a recommendation)
- `sensor.au_grocery_provider_status` (`ok` / `degraded` / `cached` / `unchecked`, with compact per-store status attributes)

### Services
- `au_grocery_compare.refresh_prices` — Optional `force: true` to bypass fresh cache.
- `au_grocery_compare.clear_bought` — Optional `store: woolworths | coles | aldi`; preserves pinned SKUs.
- `au_grocery_compare.pin_product` — Pin `{query, retailer, product_id}` permanently across trips.
- `au_grocery_compare.mark_monthly_discount_used` — Record voucher use in the current period. Pass `retailer` (`woolworths`, `coles`, or `aldi`), optional `used: false` to undo, and optional `entry_id` to target a single list.

---

## Development & Testing

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python pytest pytest-asyncio pytest-homeassistant-custom-component ruff aioresponses
.venv/bin/ruff check .
.venv/bin/ruff format --check .
node --check custom_components/au_grocery_compare/frontend/au-grocery-compare-card.js
.venv/bin/pytest -v
```

---

## License

MIT — see [LICENSE](LICENSE).
