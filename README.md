# AU Grocery Compare for Home Assistant

Compare Australian supermarket prices across **Woolworths**, **Coles**, **ALDI** and (optionally) **Amazon AU** directly inside Home Assistant — calculate whether splitting your shop saves money, pin your preferred brands, and switch to a touch-friendly **In-Store Shopping View** while walking the aisles.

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
| **Woolworths AU** | Typically **blocked** (`HTTP 403` Akamai edge) on non-browser HTTP clients | **Postcode** | Direct requests use the configured postcode. See [Set up Apify](#set-up-apify) or configure a Custom REST endpoint to use an external source. |
| **Apify (Native)** | Apify API v2 `run-sync-get-dataset-items` | **Actor-dependent** | The integration sends the configured postcode. Store-level pricing depends on whether the selected Actor uses it. |
| **Custom REST (BYO)** | User-controlled HTTP/HTTPS endpoint | **Postcode** | Receives `query`, `postcode`, `retailer`, and `limit` on every request; supports `Woolworths only`, `Blocked fallback`, or `All enabled stores` routing. |

---

## Features

- **1-Step Marketplace Install:** Automatically registers `/au_grocery_compare/au-grocery-compare-card.js` and adds the Lovelace module resource when running in storage mode.
- **Native Todo List Sync (`todo.au_grocery_list`):** Works seamlessly with Home Assistant Assist voice commands ("Add full cream milk 2L to AU Grocery List"), mobile widgets, and automations.
- **Canonical Unit-Price Normalization:** Normalizes `g`/`100g`/`kg` → `$/kg`, `mL`/`100mL`/`L` → `$/L`, `ea`/`pack` → `$/ea`, and `sheets` → `$/100 sheets` for fair cross-store comparison.
- **Basket Optimizer & Sensors:** Computes split-store total, Woolworths/Coles/ALDI single-store totals (with coverage counts), potential savings, and per-store trolley progress.
- **Store Options on the Card:** A ⚙ pop-up sheet for supermarkets, postcode, ranking, discounts and monthly vouchers.
- **Lookup As You Type:** Relevance-ranked, store-balanced product suggestions from ALDI and Coles under the quick-add box (with keyboard navigation and an explicit free-text compare option); never uses Apify credits.
- **Deals Watch List & Price History:** Tap ☆ on a search result or a list item to watch it. A daily check finds half-price and other deals (was/now, percent off, multi-buy), shows them under **Deals now** with a one-tap **Add**, and builds a price history shown when an item comes back to the list. See [Deals & Price History](#deals--price-history).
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

*(If your dashboard uses YAML resource mode rather than storage mode, manually add `/au_grocery_compare/au-grocery-compare-card.js?v=0.5.2` as a JavaScript module resource.)*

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

## Deals & Price History

**Watch.** Tap ☆ on a suggestion while typing, or on a shopping list row, to watch that product at that store. Tap ★ (or ✕ under **Watching**) to stop. A watch is a specific product, or its search term; both are saved in Home Assistant storage and carry no secrets.

**Deals now.** A card section lists every watched product that is currently on a deal: now price, was price, percent off, deal type (**HALF PRICE**, **N% OFF**, **N FOR $X**) and the end date when the source provides one. **Add** puts it on the list with that exact product chosen. Your always-on store discounts (such as Coles 5%) are applied to the price shown, and the monthly voucher logic (such as Woolworths 10%) works on the list as before.

**Price history.** The same daily check records the date, price, was-price and deal flag per product and store. When an item comes back to the list, its row shows a small sparkline with the lowest, typical (median) and current price and the date of the last deal. Items need at least two daily readings, and history is only built for products that were on the list or watch list at check time.

**One batched run.** Each day the monitor makes **one search per store covering every watched and listed product** (a single Apify run per store, not one per item). Stores using direct lookups are searched per term at the normal throttle and cost nothing. If the monthly run cap is reached the check is skipped quietly until the next month and the last known deals stay shown. The daily monitor is the only *automatic* source of Apify runs; see [Costs and troubleshooting](#costs-and-troubleshooting).

**Notifications.** Every new deal fires one `au_grocery_compare_deal_found` event (`name`, `store`, `kind`, `price`, `was_price`, `percent_off`, `saving`, `ends_at`, `product_url`). Set a **Notify service** to also send a push to that one target, for example the owner's own phone: `notify.mobile_app_<phone>`. It is empty by default, so nothing is sent to anyone. A deal is announced once; **Notify again while a deal stays on** (off by default) repeats it on every check. A deal that ends and returns is announced again.

Configure these in **Settings → Devices & Services → AU Grocery Compare → Configure → Deals & price history**:

| Option | Default | Range | Description |
|--------|---------|-------|-------------|
| **Daily check time** | `06:00` | any time | When the monitor runs |
| **Check every (days)** | `1` | `1–14` | Days between checks |
| **Minimum discount for a deal (%)** | `50` | `5–90` | Smaller markdowns are ignored |
| **Monthly external run cap** | `60` | `0–1000` | Maximum billed external runs (Apify or Custom REST, including Amazon AU) per calendar month. It counts the daily monitor, `check_deals`, and every live lookup that goes to the external provider (a new item, a changed item, **Refresh prices**). When it is reached those runs stop until next month and cached prices are shown; `0` pauses them all |
| **Price history kept (months)** | `12` | `1–36` | Older readings are dropped |
| **Notify service** | *(empty)* | `notify.<name>` | Optional single push target |
| **Notify again while a deal stays on** | off | on / off | Repeat notifications |

A restart after a missed check time runs the check about a minute after start, once per period.

## Providers & Caching (Integration Options)

Provider settings are saved in Home Assistant. The integration uses your API token server-side. Open **Settings → Devices & Services → AU Grocery Compare → Configure**.

| Option | Default | Range / Values | Description |
|--------|---------|----------------|-------------|
| **Price cache TTL (hours)** | `12` | `1–72` | How often cached prices are refreshed in the background. Background refreshes use the free direct providers only; stores routed to Apify, Custom REST or Amazon AU keep their cached prices (the daily deals check refreshes them in one batched, capped run) |
| **Candidates kept per store** | `5` | `3–10` | Top candidates retained for one-tap Swap & Pin |
| **Direct lookup throttle (s)** | `1.5` | `0.5–10.0` | Minimum polite delay between requests per retailer |
| **External price provider** | `disabled` | `disabled` / `apify` / `custom_rest` | Choose native Apify API v2 or a self-hosted Custom REST endpoint |
| **External provider store routing** | `woolworths_only` | `woolworths_only` / `blocked_fallback` / `all_enabled` | Use the provider for Woolworths only, after a direct error or empty result, or for all enabled stores |
| **External provider timeout (seconds)** | `35` | `10–90` | Timeout for Apify and Custom REST requests |
| **Apify Actor ID** | `serenido~au-supermarket-prices` | `owner~actor-name` | Any compatible AU supermarket Apify actor (`owner/actor` is normalized to `owner~actor`) |
| **Custom REST endpoint URL** | *(empty)* | `http://` or `https://` | Used when **External price provider** is `custom_rest` |
| **Apify API token** | *(empty)* | Masked secret | Sent only to Apify (and used for Amazon AU), via the `Authorization: Bearer` header. Leave blank on save to keep the saved token; tick **Remove the saved Apify API token** to delete it |
| **Custom REST bearer token** | *(empty)* | Masked secret | Sent only to your **Custom REST endpoint URL**. Leave blank on save to keep the saved token; tick **Remove the saved Custom REST token** to delete it |

The two tokens are stored as separate options and each is only ever sent to its own service: switching the provider between Apify and Custom REST never moves a token from one to the other. Existing installs are migrated automatically: the single token saved by earlier versions is moved to whichever service is selected (Apify, or Custom REST), or to Apify when only Amazon AU used it; with no external service in use it is dropped.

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

## Amazon AU (optional)

Amazon AU sells many pantry and grocery items. It is **off by default**: enable **Amazon AU** under the card's **Store Options**, and add your Apify API token (see [Set up Apify](#set-up-apify)). Amazon AU always uses the **Apify API token**, even when the external provider is set to Custom REST, and never the Custom REST token.

- **Source:** a configurable Apify search Actor, default `gio21~amazon-search` with domain `amazon.com.au` (Options → **Amazon AU**). Amazon has no free direct lookup and is never used for typing suggestions.
- **Cost:** one Actor run per item lookup (a new or edited item, or **Refresh prices** with one run per active item) and about US$0.001 per result. The daily deals check batches every tracked term into a single Amazon run. **Results fetched per item** (default 8) caps the spend. Every Amazon run counts toward the **Monthly external run cap**, and background cache-TTL refreshes never start one.
- **Grocery filtering:** the Actor returns no category, so results are filtered by relevance to your search words, an editable **skip titles containing** list (defaults remove cases, chargers, toys, supplements and similar), and optionally sponsored rows.
- **Unit price:** read from the title where it states a size or multipack (for example `1 Litre (Pack of 3)` becomes `$2.20 / L`); items without a stated size are ranked by pack price only.
- **Delivery and Prime:** the Actor does not report Prime or delivery fees, so prices exclude delivery and are labelled **+ delivery** (switch off with **Flag that delivery or Prime may apply**). Amazon's sale or list price is not shown as a special.
- **Assume free delivery (I have Prime):** off by default. When on, Amazon prices are treated as delivered free, so the **+ delivery** flag is dropped and a small **Prime** note is shown instead; the prices are compared with the other stores exactly as before. Set it under Options → **Amazon AU**. Previously cached Amazon results update on their next refresh.

## Set up Apify

Apify is an optional cloud provider. Woolworths typically blocks direct requests from this integration, and Coles can also block or rate-limit them. Apify runs a separate Actor using the item search, requested retailer, and postcode sent by Home Assistant.

1. [Create an Apify account](https://console.apify.com/sign-up). In **Apify Console → Settings → API & Integrations**, select **Create a new token** under **Personal API tokens**. Give it a name, choose an expiration, create it, and copy it when Apify displays it. Keep the token private. [Apify API token instructions](https://docs.apify.com/account/api-tokens)
2. Start with the integration's default Actor, **Coles, Woolworths & ALDI Scraper**, with ID `serenido~au-supermarket-prices`. Its public schema accepts `searchTerms` and `maxItemsPerStore`. Its retailer switches default to all three stores, and it does not document a postcode field. Home Assistant routing determines when the Actor is called and which labelled rows are used, so the Actor may query and charge for more than one retailer even on **Woolworths only**. Treat the default Actor's prices as having unverified postcode coverage. [Actor in Apify Store](https://apify.com/serenido/au-supermarket-prices) · [Actor input schema](https://apify.com/serenido/au-supermarket-prices/input-schema)
3. Open **Settings → Devices & Services → AU Grocery Compare → Configure**. In **Providers & Caching**, enter these settings and select **Submit**.

   | Field | Value |
   |-------|-------|
   | **External price provider** | **Apify (native API v2 token)** |
   | **External provider store routing** | **Woolworths only (keeps ALDI & Coles free/direct)** for an initial test. **Blocked fallback** tries direct first and can use Apify after a direct error or empty result. **All enabled stores** sends each enabled store's regular lookups to Apify. |
   | **External provider timeout (seconds)** | Start with `35` seconds. The field accepts `10–90` seconds. |
   | **Apify Actor ID (owner~actor-name)** | `serenido~au-supermarket-prices`, or the ID of a compatible Actor. The form also accepts `owner/actor-name` and normalizes it. |
   | **Custom REST endpoint URL (http:// or https://)** | Leave blank for Apify. |
   | **Apify API token** | Paste the token on first setup or when replacing it. Leave blank on later edits to retain the saved token, or tick **Remove the saved Apify API token** to delete it. |

4. Enable **Woolworths** in the card's **Store Options** and add one new item using the free-text compare option. The typing suggestions alone use direct providers. After the item lookup finishes, click the status indicator in the card header to open **Provider Health**. The Woolworths row should show source `apify` and status `ok`. Also check that the item has a price, since a valid response with no usable products can still show `ok`. Check **Runs** in Apify Console for the matching run and its dataset. [Apify Console navigation](https://docs.apify.com/account/console)

### Choose another Actor

Check its **Input**, **Output**, and **Pricing** tabs first. Home Assistant sends a JSON request to Apify's synchronous dataset endpoint with `searchTerms`, `query` and `search`, retailer fields `stores`, `supermarkets` and `retailer`, a `postcode`, and result caps `maxItemsPerStore` and `maxResults`. Choose an Actor that can search via those inputs without extra required fields and can finish within the configured timeout. Dataset rows need a product name and a positive AUD price, for example `name` and `price`. For multi-retailer results, rows should identify the chain, for example `retailer: woolworths`. Check that the Actor documents use of `postcode` if you need local pricing. The Actor ID alone does not verify compatibility. [Apify synchronous dataset API](https://docs.apify.com/api/v2/actor-run-sync-get-dataset-items-post)

### Costs and troubleshooting

**What starts an Apify run.** Only three things do, and each one counts toward the **Monthly external run cap**: the daily deals monitor (batched, below), `au_grocery_compare.check_deals`, and a live lookup for an item you add or change or when you press **Refresh prices** (one run per item per Apify-routed store). The background refresh every price cache TTL never starts one: for Apify-routed stores it serves the cached prices. When the cap is reached, live lookups stop and cached prices stay shown (the store's status reads `quota_exceeded`) until the next calendar month or until you raise the cap.

**Deals and price history cost.** The daily monitor is the only automatic source of Apify runs. With Apify routing set to **Woolworths only** it starts **one run per day** that carries every watched and listed item as `searchTerms`. With **All enabled stores** it starts one run per store per day. With Amazon AU enabled, add one more run per day (Amazon is always an external lookup). Raise **Check every (days)** or lower the **Monthly external run cap** to spend less: at the defaults the cap allows 60 runs a month, so one store daily (about 30 runs) fits and two stores daily uses the cap by day 30. Each run is charged by the Actor per run start and per product saved, and the batched run returns more products than a single lookup, so check the Actor's pricing. Checking the card's **↻** in **Deals now** or calling `au_grocery_compare.check_deals` also uses a run and counts toward the cap. The default Actor does not document promotion fields, so deals rely on rows that include a was price (for example `wasPrice`) and optionally `promotionText` (for example `2 for $6`) and an end date (for example `specialEndDate`); rows without them are never reported as deals.

Apify's Free plan currently includes $5 in monthly usage credits and requires no credit card. The default Actor lists charges for starting a run and for products saved. Check the Actor's pricing for your plan and monitor usage under **Billing** in Apify Console. The integration reuses fresh cached lookups for the configured TTL (12 hours by default). A new item, or a manual refresh once its cache has expired, can start a run; the automatic TTL refresh does not. The card's **Refresh prices** button forces lookups for all active items (one run each), so use a new one-item search for the initial test. [Apify plans](https://apify.com/pricing) · [Default Actor pricing](https://apify.com/serenido/au-supermarket-prices/pricing)

| Provider Health or symptom | What to check |
|----------------------------|---------------|
| `auth_error` (HTTP 401 or 403 from Apify) | Check the token's expiry and permissions and whether your account can run the Actor. Paste a current token in **Configure**. |
| `quota_exceeded` (HTTP 402) or `rate_limited` (HTTP 429) | Check plan usage and Actor charges for 402. For 429, allow time before retrying. If matching cached prices are available, they can still appear for up to seven days. |
| `error`, timeout or HTTP 404 | Check the Actor ID and availability and look up the run in Apify Console. If a valid run needs more than 35 seconds, increase the timeout within the supported range. |
| `apify` / `ok` with no price | Inspect the dataset for usable price rows from the requested retailer. Try a specific product and check the Actor's current input and output schema. |
| `direct` / `blocked`, or no Apify run | Confirm the provider mode, routing, and enabled store. A cached result can skip the call. In **Blocked fallback**, a direct result can satisfy the lookup. |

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

> **Security:** The Apify and Custom REST tokens are stored as separate Home Assistant config entry options, each sent only to its own service. Both tokens, the Custom REST endpoint URL (URLs can carry keys) and your postcode are redacted as `**REDACTED**` in the diagnostics download (`diagnostics.py`, via `async_redact_data`). Tokens are never logged and never sent over the WebSocket API. Endpoint URLs are validated to `http://` or `https://` only.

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
- `sensor.au_grocery_deals_on_now` (number of watched products on deal, with `runs_this_month`, `monthly_run_cap`, `last_checked`)
- `sensor.au_grocery_watch_<product>_<store>` — one per watched product (`on_deal` / `regular` / `unknown`, with `price`, `was_price`, `saving`, `percent_off`, `deal_type`, `deal_ends`, `store`, `last_checked`); removed with the watch
- `sensor.au_grocery_provider_status` (`ok` / `degraded` / `cached` / `unchecked`, with compact per-store status attributes)

### Services
- `au_grocery_compare.refresh_prices` — Optional `force: true` to bypass fresh cache.
- `au_grocery_compare.clear_bought` — Optional `store: woolworths | coles | aldi`; preserves pinned SKUs.
- `au_grocery_compare.pin_product` — Pin `{query, retailer, product_id}` permanently across trips.
- `au_grocery_compare.check_deals` — Run the price and deal check now (counts toward the monthly run cap).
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
