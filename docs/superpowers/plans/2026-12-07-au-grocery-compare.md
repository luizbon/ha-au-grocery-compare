# AU Grocery Compare Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build v0.1.0 of **AU Grocery Compare** (`luizbon/ha-au-grocery-compare`), a Home Assistant Marketplace (HACS) custom integration with a bundled zero-build Lovelace card for comparing Woolworths, Coles, and ALDI AU grocery prices and checking off items in-store.

**Architecture:** Clean, modular Python package under `custom_components/au_grocery_compare/` separating data models, storage, matching/unit-price normalization, basket optimization, pluggable HTTP providers (Woolworths, Coles, ALDI, optional BYO REST/Apify), coordinator, Home Assistant entities (`todo`, `sensor`), WebSocket API, services, and Config/Options Flow. On setup, `__init__.py` registers `/au_grocery_compare/au-grocery-compare-card.js` as a static path and Lovelace resource so users get backend + UI in a single Marketplace install.

**Tech Stack:** Python 3.13, Home Assistant Core APIs (`aiohttp`, `Store`, `DataUpdateCoordinator`, `TodoListEntity`, `SensorEntity`, `websocket_api`, `ConfigFlow`/`OptionsFlow`), zero-build ES Module Web Component (`au-grocery-compare-card.js`), `pytest` + `pytest-homeassistant-custom-component` + `aioresponses`, `ruff`, Node.js syntax/unit checks, GitHub Actions (`ci.yml`, `validate.yml`).

## Global Constraints

- Domain: `au_grocery_compare`; Marketplace Display Name: `AU Grocery Compare`; Version: `0.1.0`; License: MIT.
- Zero personal data anywhere in repo, fixtures, or tests (use generic AU postcodes like `2000` and synthetic/public product fixtures only).
- Zero CAPTCHA solving, anti-bot bypass, or headless browser evasion. HTTP 403/429/HTML challenges immediately classify as `blocked` or `rate_limited`, back off cleanly, and fall back to cache.
- Never hardcode user settings — postcode, enabled stores, ranking mode (`unit_price`/`pack_price`), cache TTL (`1-72` h, default `12`), stale fallback days (`7`), max candidates (`3-10`, default `5`), request throttle seconds (default `1.5`), and BYO REST/Apify settings live in Config Flow / Options Flow.
- Zero credential leakage — BYO auth tokens are stored in config entry options, never logged, redacted in diagnostics, and never sent over WebSocket payloads.
- BYO endpoint URLs must be validated to `http://` or `https://` only.
- Hassfest & HACS compliance: `manifest.json` keys ordered (`domain`, `name`, then alphabetical); valid `hacs.json`, `strings.json`, `translations/en.json`, `services.yaml`.
- Strict TDD for every backend module: write failing tests first, verify failure, implement minimal passing code, verify green, commit.

---

## File Map

| File | Responsibility |
|------|----------------|
| `hacs.json` | HACS / Home Assistant Marketplace metadata |
| `LICENSE` | MIT License |
| `README.md` | Install guide, UX overview, Options Flow guide, BYO REST/Apify JSON contract, API disclaimer |
| `pyproject.toml` | `pytest` and `ruff` configuration |
| `.gitignore` | Ignore `.venv/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/` |
| `.github/workflows/ci.yml` | Runs `ruff`, `pytest`, and Node.js frontend card verification |
| `.github/workflows/validate.yml` | Runs `home-assistant/actions/hassfest` and `hacs/action` |
| `custom_components/au_grocery_compare/manifest.json` | HA integration manifest |
| `custom_components/au_grocery_compare/const.py` | Domain constants, defaults, config keys, WS commands, frontend URL |
| `custom_components/au_grocery_compare/models.py` | `RetailerId`, `ProductCandidate`, `PinnedMatch`, `GroceryItem`, `ProviderHealth`, `BasketSummary` + serialization helpers |
| `custom_components/au_grocery_compare/matcher.py` | Query normalization, pack-size parsing, canonical unit-price normalization (`$/kg`, `$/L`, `$/ea`, `$/100 sheets`), deterministic candidate ranking |
| `custom_components/au_grocery_compare/optimizer.py` | Split-store vs single-store basket math, savings calculation, per-store in-store metrics (`remaining`/`bought` counts & totals) |
| `custom_components/au_grocery_compare/storage.py` | Persisted `Store` wrapper for items, pinned SKU mappings (preserved across clear-bought), and bounded LRU price cache |
| `custom_components/au_grocery_compare/providers/base.py` | `PriceProvider` protocol, `ProviderResult`, per-retailer token-bucket throttler, challenge HTML detection |
| `custom_components/au_grocery_compare/providers/woolworths.py` | Woolworths AU public catalog adapter |
| `custom_components/au_grocery_compare/providers/coles.py` | Coles AU public catalog adapter with clean block/rate-limit handling |
| `custom_components/au_grocery_compare/providers/aldi.py` | ALDI AU v3 public catalog adapter |
| `custom_components/au_grocery_compare/providers/byo_rest.py` | User-configured BYO REST / Apify provider |
| `custom_components/au_grocery_compare/coordinator.py` | Debounced lookups, concurrent retailer fan-out, cache + stale fallback, state notifications, item CRUD |
| `custom_components/au_grocery_compare/todo.py` | `todo.au_grocery_list` entity synced 1:1 with coordinator items |
| `custom_components/au_grocery_compare/sensor.py` | 6 sensors: split total, Woolworths/Coles/ALDI totals, potential savings, provider status |
| `custom_components/au_grocery_compare/websocket_api.py` | 9 WebSocket commands for reactive card updates (never exposes BYO tokens) |
| `custom_components/au_grocery_compare/config_flow.py` | Config Flow + Options Flow with postcode & BYO URL validation |
| `custom_components/au_grocery_compare/services.yaml` | Service definitions (`refresh_prices`, `clear_bought`, `pin_product`) |
| `custom_components/au_grocery_compare/strings.json` | UI strings for config/options flow & services |
| `custom_components/au_grocery_compare/translations/en.json` | English translation copy |
| `custom_components/au_grocery_compare/__init__.py` | Integration setup, static JS registration, Lovelace resource auto-registration, service handlers, unload |
| `custom_components/au_grocery_compare/frontend/au-grocery-compare-card.js` | Zero-build ES module Web Component (Shop / By Store / Compare tabs, Swap & Pin sheet, theme-native light/dark polish) |
| `tests/conftest.py` | Shared pytest fixtures & HA custom component enablement |
| `tests/fixtures/*.json` | Synthetic realistic JSON payloads for Woolworths, Coles, ALDI, and BYO REST |
| `tests/test_matcher.py` | Unit tests for unit-price normalization, pack-size parsing, token matching, pinning |
| `tests/test_optimizer.py` | Unit tests for split/single totals, savings, partial coverage, overrides, bought metrics |
| `tests/test_storage.py` | Unit tests for persistence, LRU eviction, stale cache, and pin preservation across clear-bought |
| `tests/test_providers.py` | Unit tests for all 4 providers, throttling, 403/429/HTML challenge/timeout handling |
| `tests/test_todo_and_sensors.py` | Integration tests for `todo`, sensors, coordinator cache fallback, and services |
| `tests/test_websocket_api.py` | Integration tests for all 9 WS commands + credential redaction |
| `tests/test_config_flow.py` | Integration tests for Config Flow & Options Flow validation and defaults |
| `tests/test_frontend_card.py` | Node.js syntax + behavioral DOM/logic tests for `au-grocery-compare-card.js` |

---

### Task 1: Project Packaging, Config & CI Scaffolding

**Files:**
- Create: `hacs.json`, `LICENSE`, `pyproject.toml`, `.gitignore`, `.github/workflows/ci.yml`, `.github/workflows/validate.yml`
- Create: `custom_components/au_grocery_compare/manifest.json`, `custom_components/au_grocery_compare/const.py`
- Create: `tests/conftest.py`

**Interfaces:**
- Produces: `DOMAIN = "au_grocery_compare"`, config/option keys (`CONF_LIST_NAME`, `CONF_POSTCODE`, `CONF_ENABLED_STORES`, `CONF_RANKING_MODE`, `CONF_CACHE_TTL_HOURS`, `CONF_STALE_FALLBACK_DAYS`, `CONF_MAX_CANDIDATES`, `CONF_THROTTLE_SECONDS`, `CONF_BYO_ENABLED`, `CONF_BYO_URL`, `CONF_BYO_TOKEN`, `CONF_BYO_STORE_MODES`), default constants, WS command names, and `FRONTEND_URL`.

- [ ] **Step 1:** Create `hacs.json`, `LICENSE`, `pyproject.toml`, `.gitignore`.
- [ ] **Step 2:** Create `custom_components/au_grocery_compare/manifest.json` (keys strictly ordered for hassfest) and `const.py`.
- [ ] **Step 3:** Create `.github/workflows/ci.yml` and `.github/workflows/validate.yml`.
- [ ] **Step 4:** Create `tests/conftest.py` enabling `auto_enable_custom_integrations`.
- [ ] **Step 5:** Run `.venv/bin/ruff check .` to verify clean lint config, then commit.

---

### Task 2: Data Models (`models.py`)

**Files:**
- Create: `custom_components/au_grocery_compare/models.py`
- Test: `tests/test_models.py` (or covered via `tests/test_storage.py` & `tests/test_matcher.py`)

**Interfaces:**
- Produces:
  - `RetailerId(StrEnum)`: `WOOLWORTHS = "woolworths"`, `COLES = "coles"`, `ALDI = "aldi"`
  - `ProductCandidate`: dataclass with `to_dict()` / `from_dict()`
  - `PinnedMatch`: dataclass with `normalized_query`, `pinned_ids: dict[RetailerId, str]`, `snapshots: dict[RetailerId, ProductCandidate]`
  - `GroceryItem`: dataclass with `uid`, `name`, `normalized_query`, `quantity`, `bought`, `bought_at`, `bought_store`, `matches`, `candidates`, `pinned`, `selected_store` + `to_dict()` / `from_dict()`
  - `ProviderHealth`: dataclass with `retailer`, `status`, `last_success_at`, `last_error`, `source`
  - `StoreBucketMetrics`: dataclass with `remaining_count`, `bought_count`, `remaining_total_aud`, `bought_total_aud`
  - `BasketSummary`: dataclass with `split_total_aud`, `store_totals_aud`, `store_matched_counts`, `total_active_items`, `unmatched_count`, `best_single_store`, `best_single_store_complete`, `potential_savings_aud`, `by_store_buckets`

- [ ] **Step 1:** Write failing unit tests for model serialization round-trips in `tests/test_storage.py` (initial section).
- [ ] **Step 2:** Run pytest and verify ImportError failure.
- [ ] **Step 3:** Implement `custom_components/au_grocery_compare/models.py`.
- [ ] **Step 4:** Run pytest and verify PASS.

---

### Task 3: Product Matcher & Unit-Price Normalizer (`matcher.py`)

**Files:**
- Create: `custom_components/au_grocery_compare/matcher.py`
- Test: `tests/test_matcher.py`

**Interfaces:**
- Consumes: `models.ProductCandidate`, `models.RetailerId`
- Produces:
  - `normalize_query(text: str) -> str`
  - `parse_pack_size(text: str) -> tuple[float, str] | None` (returns `(amount_in_canonical_unit, canonical_unit)` where unit is `kg`, `L`, `ea`, or `100 sheets`)
  - `normalize_unit_price(unit_price_text: str | None, price_aud: float, pack_size_text: str | None) -> tuple[float | None, str | None, str]`
  - `rank_candidates(query: str, candidates: list[ProductCandidate], ranking_mode: str = "unit_price", pinned_product_id: str | None = None, pinned_snapshot: ProductCandidate | None = None, max_candidates: int = 5) -> tuple[ProductCandidate | None, list[ProductCandidate]]`

- [ ] **Step 1:** Write failing tests in `tests/test_matcher.py` covering:
  - `g`/`100g`/`kg` → `$/kg`
  - `mL`/`100mL`/`L` → `$/L`
  - `ea`/`pack`/`100 sheets` → `$/ea` / `$/100 sheets`
  - Multipacks (`6 x 250mL`, `12 pack`)
  - Fallback calculation from `price_aud` + `pack_size_text` when retailer omits `unit_price_display`
  - Deterministic token + pack-size + stock scoring and tie-breaking by `unit_price` vs `pack_price`
  - Pinned SKU priority (live match wins; snapshot fallback when temporarily absent)
- [ ] **Step 2:** Run pytest to verify RED.
- [ ] **Step 3:** Implement `custom_components/au_grocery_compare/matcher.py`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 4: Basket Optimizer (`optimizer.py`)

**Files:**
- Create: `custom_components/au_grocery_compare/optimizer.py`
- Test: `tests/test_optimizer.py`

**Interfaces:**
- Consumes: `models.GroceryItem`, `models.RetailerId`, `models.BasketSummary`, `models.StoreBucketMetrics`
- Produces:
  - `pick_best_store(item: GroceryItem, enabled_stores: list[RetailerId], ranking_mode: str = "unit_price") -> RetailerId | None`
  - `optimize_basket(items: list[GroceryItem], enabled_stores: list[RetailerId], ranking_mode: str = "unit_price") -> tuple[dict[str, RetailerId | None], BasketSummary]`

- [ ] **Step 1:** Write failing tests in `tests/test_optimizer.py` covering:
  - Cheapest store selection by `unit_price` when canonical units match, falling back to `pack_price` when units differ
  - Always `pack_price` mode
  - Manual `selected_store` override precedence
  - Quantity multiplication in split and single-store totals
  - Partial coverage handling (e.g. ALDI only matches 2/4 items; savings compared against cheapest complete store, or highest-coverage comparable store with `best_single_store_complete=False`)
  - Bought vs remaining per-store bucket counts and AUD subtotals
- [ ] **Step 2:** Run pytest to verify RED.
- [ ] **Step 3:** Implement `custom_components/au_grocery_compare/optimizer.py`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 5: Persistent Storage & Bounded LRU Price Cache (`storage.py`)

**Files:**
- Create: `custom_components/au_grocery_compare/storage.py`
- Test: `tests/test_storage.py`

**Interfaces:**
- Consumes: `models.*`, `homeassistant.helpers.storage.Store`
- Produces:
  - `GroceryStore` class with `async_load()`, `async_save()`, item CRUD, `clear_bought(store: RetailerId | None = None)` (preserving pins), `pin_match(...)`, `unpin_match(...)`, `get_pinned(...)`, `get_cache(retailer, postcode, normalized_query, ttl_hours, stale_days) -> tuple[list[ProductCandidate] | None, bool]` (`is_stale`), `set_cache(...)` with bounded LRU eviction (`max_cache_entries = 500`).

- [ ] **Step 1:** Write failing tests in `tests/test_storage.py` covering save/reload round-trip, clear-bought preserving pinned SKUs, single-store clear-bought, fresh vs stale vs expired cache retrieval, and LRU eviction at max entries.
- [ ] **Step 2:** Run pytest to verify RED.
- [ ] **Step 3:** Implement `custom_components/au_grocery_compare/storage.py`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 6: Pluggable Price Providers (`providers/`)

**Files:**
- Create: `custom_components/au_grocery_compare/providers/__init__.py`
- Create: `custom_components/au_grocery_compare/providers/base.py`
- Create: `custom_components/au_grocery_compare/providers/woolworths.py`
- Create: `custom_components/au_grocery_compare/providers/coles.py`
- Create: `custom_components/au_grocery_compare/providers/aldi.py`
- Create: `custom_components/au_grocery_compare/providers/byo_rest.py`
- Create: `tests/fixtures/woolworths_milk.json`, `tests/fixtures/coles_milk.json`, `tests/fixtures/aldi_milk.json`, `tests/fixtures/byo_rest_response.json`
- Test: `tests/test_providers.py`

**Interfaces:**
- Consumes: `models.ProductCandidate`, `models.RetailerId`, `matcher.normalize_unit_price`
- Produces:
  - `ProviderResult(retailer, status, candidates, error, source)`
  - `PriceProvider` protocol: `async def search(self, query: str, postcode: str, limit: int) -> ProviderResult`
  - `RetailerThrottler` (per-retailer async rate limiter honoring configurable `throttle_seconds`)
  - `WoolworthsProvider`, `ColesProvider`, `AldiProvider`, `ByoRestProvider`

- [ ] **Step 1:** Create realistic synthetic JSON fixtures under `tests/fixtures/` (zero personal data, generic AU grocery items like full cream milk 2L, free range eggs 12pk, Greek yoghurt 1kg).
- [ ] **Step 2:** Write failing tests in `tests/test_providers.py` covering Woolworths/Coles/ALDI parsing, HTTP 403 → `blocked`, HTTP 429 → `rate_limited`, HTML challenge body → `blocked`, `asyncio.TimeoutError` → `error`, polite throttling timing, and BYO REST dict + list JSON formats with Bearer auth header.
- [ ] **Step 3:** Run pytest to verify RED.
- [ ] **Step 4:** Implement `providers/base.py`, `woolworths.py`, `coles.py`, `aldi.py`, `byo_rest.py`, `__init__.py`.
- [ ] **Step 5:** Run pytest to verify GREEN, then commit.

---

### Task 7: Coordinator, Entities (`todo`, `sensor`), Services & Integration Setup

**Files:**
- Create: `custom_components/au_grocery_compare/coordinator.py`
- Create: `custom_components/au_grocery_compare/todo.py`
- Create: `custom_components/au_grocery_compare/sensor.py`
- Create: `custom_components/au_grocery_compare/services.yaml`
- Create: `custom_components/au_grocery_compare/__init__.py`
- Test: `tests/test_todo_and_sensors.py`

**Interfaces:**
- Consumes: `storage.GroceryStore`, `providers.*`, `matcher.rank_candidates`, `optimizer.optimize_basket`
- Produces:
  - `GroceryCompareCoordinator` with `async_add_item`, `async_update_item`, `async_toggle_bought`, `async_remove_item`, `async_clear_bought`, `async_select_candidate`, `async_unpin_match`, `async_refresh_prices`, `get_frontend_payload()` (guaranteed token-free)
  - Entities: `todo.au_grocery_list`, `sensor.au_grocery_split_total`, `sensor.au_grocery_woolworths_total`, `sensor.au_grocery_coles_total`, `sensor.au_grocery_aldi_total`, `sensor.au_grocery_potential_savings`, `sensor.au_grocery_provider_status`
  - Services: `au_grocery_compare.refresh_prices`, `au_grocery_compare.clear_bought`, `au_grocery_compare.pin_product`
  - Auto-registration of `/au_grocery_compare/au-grocery-compare-card.js` and Lovelace resource

- [ ] **Step 1:** Write failing tests in `tests/test_todo_and_sensors.py` covering setup, todo add/check/rename/delete syncing, all 6 sensor states & attributes (no bloated candidates), live lookup + stale cache fallback when provider returns 403/429, and all 3 services.
- [ ] **Step 2:** Run pytest to verify RED.
- [ ] **Step 3:** Implement `coordinator.py`, `todo.py`, `sensor.py`, `services.yaml`, `__init__.py`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 8: WebSocket API (`websocket_api.py`)

**Files:**
- Create: `custom_components/au_grocery_compare/websocket_api.py`
- Test: `tests/test_websocket_api.py`

**Interfaces:**
- Consumes: `coordinator.GroceryCompareCoordinator`
- Produces: `async_register_websocket_commands(hass)` registering all 9 WS commands:
  - `au_grocery_compare/subscribe`
  - `au_grocery_compare/add_item`
  - `au_grocery_compare/update_item`
  - `au_grocery_compare/toggle_bought`
  - `au_grocery_compare/remove_item`
  - `au_grocery_compare/clear_bought`
  - `au_grocery_compare/select_candidate`
  - `au_grocery_compare/unpin_match`
  - `au_grocery_compare/refresh`

- [ ] **Step 1:** Write failing tests in `tests/test_websocket_api.py` testing every WS command, live push updates on `subscribe`, pin persistence after `clear_bought`, and verifying BYO token is never present in any WS response/event.
- [ ] **Step 2:** Run pytest to verify RED.
- [ ] **Step 3:** Implement `websocket_api.py` and wire registration in `__init__.py`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 9: Config Flow, Options Flow & Translations

**Files:**
- Create: `custom_components/au_grocery_compare/config_flow.py`
- Create: `custom_components/au_grocery_compare/strings.json`
- Create: `custom_components/au_grocery_compare/translations/en.json`
- Test: `tests/test_config_flow.py`

**Interfaces:**
- Consumes: `const.*`
- Produces: `AuGroceryCompareConfigFlow`, `AuGroceryCompareOptionsFlow` with validation for 4-digit AU postcode, at least one enabled store, valid ranges for TTL/candidates/throttle, and `http://`/`https://` URL validation for BYO endpoint.

- [ ] **Step 1:** Write failing tests in `tests/test_config_flow.py` covering valid setup, invalid postcode (non-4-digit), no stores selected, Options Flow updates (ranking mode, TTL, candidates, throttle, BYO enable + valid/invalid URL like `ftp://` or `file://`), and token preservation when left blank on options edit.
- [ ] **Step 2:** Run pytest to verify RED.
- [ ] **Step 3:** Implement `config_flow.py`, `strings.json`, and `translations/en.json`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 10: Bundled Custom Lovelace Card (`au-grocery-compare-card.js`)

**Files:**
- Create: `custom_components/au_grocery_compare/frontend/au-grocery-compare-card.js`
- Test: `tests/test_frontend_card.py`

**Interfaces:**
- Consumes: WebSocket API (`au_grocery_compare/subscribe` + mutations)
- Produces: Custom element `au-grocery-compare-card` registered in `window.customCards` with:
  - Top Quick-Add input + refresh button + provider health dot/popover
  - Basket Summary strip (Split Total + Save pill + Woolworths/Coles/ALDI totals)
  - **Shop** tab: store filter pills (`All`, `Woolworths`, `Coles`, `ALDI`), live progress header (`X / Y in basket · $AA.AA in trolley · $BB.BB left`), large touch checkboxes, collapsible **In Basket** section with one-tap undo, **Clear bought** button
  - **By Store** tab: grouped buckets (`Woolworths`, `Coles`, `ALDI`, `Unmatched`) with runner-up delta and store override selector
  - **Compare** tab: side-by-side matrix with pack price, unit price, special/half-price badge, winner highlight, and tap-to-open **Swap & Pin sheet** ("Use this trip" / "Pin for future lists")
  - Pure Home Assistant CSS theme tokens (automatic light/dark) + store accents (`#178841` Woolworths green, `#e01a22` Coles red, `#0046ad` ALDI blue)

- [ ] **Step 1:** Write failing frontend tests in `tests/test_frontend_card.py` using Node.js (`node --check` + simulated DOM/WebSocket rendering tests verifying Shop/By Store/Compare views, progress counter math, bought toggle, clear-bought, and Swap & Pin sheet).
- [ ] **Step 2:** Run pytest on `tests/test_frontend_card.py` to verify RED.
- [ ] **Step 3:** Implement `custom_components/au_grocery_compare/frontend/au-grocery-compare-card.js`.
- [ ] **Step 4:** Run pytest to verify GREEN, then commit.

---

### Task 11: Documentation, Full Verification & Pull Request

**Files:**
- Create: `README.md`

- [ ] **Step 1:** Write comprehensive `README.md` with Marketplace install instructions, feature highlights, ASCII/Mermaid architecture & UX overview, Options Flow reference, BYO REST/Apify JSON schema contract, and explicit non-official API disclaimer.
- [ ] **Step 2:** Run full verification locally:
  - `.venv/bin/pytest -v`
  - `.venv/bin/ruff check .`
  - `.venv/bin/ruff format --check .`
  - `node --check custom_components/au_grocery_compare/frontend/au-grocery-compare-card.js`
  - Verify zero personal data / tokens / hardcoded user settings via `git grep`
- [ ] **Step 3:** Commit, push `feat/au-grocery-compare-v01`, open PR against `main` on `luizbon/ha-au-grocery-compare`, and monitor GitHub Actions CI (`ci.yml` + `validate.yml`) until all checks pass.
