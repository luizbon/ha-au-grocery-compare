"""Constants for AU Grocery Compare."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "au_grocery_compare"
VERSION = "0.3.0"

PLATFORMS: list[Platform] = [Platform.TODO, Platform.SENSOR]

# Static frontend card registration
FRONTEND_BASE_URL = f"/{DOMAIN}"
FRONTEND_CARD_FILENAME = "au-grocery-compare-card.js"
FRONTEND_CARD_URL = f"{FRONTEND_BASE_URL}/{FRONTEND_CARD_FILENAME}"
FRONTEND_CARD_RESOURCE_URL = f"{FRONTEND_CARD_URL}?v={VERSION}"

# Config & Options keys
CONF_LIST_NAME = "list_name"
CONF_POSTCODE = "postcode"
CONF_ENABLED_STORES = "enabled_stores"
CONF_RANKING_MODE = "ranking_mode"
CONF_CACHE_TTL_HOURS = "cache_ttl_hours"
CONF_STALE_FALLBACK_DAYS = "stale_fallback_days"
CONF_MAX_CANDIDATES = "max_candidates"
CONF_THROTTLE_SECONDS = "throttle_seconds"
CONF_STORE_DISCOUNTS = "store_discounts"

# External provider (Apify / Custom REST) keys
CONF_EXTERNAL_PROVIDER_MODE = "external_provider_mode"
CONF_EXTERNAL_ROUTING = "external_routing"
CONF_EXTERNAL_TIMEOUT_SECONDS = "external_timeout_seconds"
CONF_APIFY_ACTOR_ID = "apify_actor_id"
CONF_BYO_ENABLED = "byo_enabled"
CONF_BYO_URL = "byo_url"
CONF_BYO_TOKEN = "byo_token"
CONF_BYO_WOOLWORTHS_MODE = "byo_woolworths_mode"
CONF_BYO_COLES_MODE = "byo_coles_mode"
CONF_BYO_ALDI_MODE = "byo_aldi_mode"

# Defaults (never hardcoded in card or automations; all editable in Config/Options Flow)
DEFAULT_LIST_NAME = "AU Grocery List"
DEFAULT_POSTCODE = "2000"
DEFAULT_ENABLED_STORES = ["woolworths", "coles", "aldi"]
DEFAULT_RANKING_MODE = "unit_price"
DEFAULT_CACHE_TTL_HOURS = 12
DEFAULT_STALE_FALLBACK_DAYS = 7
DEFAULT_MAX_CANDIDATES = 5
DEFAULT_THROTTLE_SECONDS = 1.5
DEFAULT_REQUEST_TIMEOUT_SECONDS = 10.0
DEFAULT_EXTERNAL_TIMEOUT_SECONDS = 35
DEFAULT_MAX_CACHE_ENTRIES = 500
DEFAULT_DEBOUNCE_SECONDS = 0.75
DEFAULT_APIFY_ACTOR_ID = "serenido~au-supermarket-prices"

# Ranking modes
RANKING_UNIT_PRICE = "unit_price"
RANKING_PACK_PRICE = "pack_price"
RANKING_MODES = [RANKING_UNIT_PRICE, RANKING_PACK_PRICE]

# External provider modes
EXTERNAL_MODE_DISABLED = "disabled"
EXTERNAL_MODE_APIFY = "apify"
EXTERNAL_MODE_CUSTOM_REST = "custom_rest"
EXTERNAL_PROVIDER_MODES = [
    EXTERNAL_MODE_DISABLED,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
]

# External provider routing modes
ROUTING_WOOLWORTHS_ONLY = "woolworths_only"
ROUTING_BLOCKED_FALLBACK = "blocked_fallback"
ROUTING_ALL_ENABLED = "all_enabled"
EXTERNAL_ROUTING_MODES = [
    ROUTING_WOOLWORTHS_ONLY,
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_ALL_ENABLED,
]

# Legacy per-store BYO modes (retained for backwards compatibility with v0.1.0/v0.1.1 configs)
BYO_MODE_NONE = "none"
BYO_MODE_FALLBACK = "fallback"
BYO_MODE_OVERRIDE = "override"
BYO_MODES = [BYO_MODE_NONE, BYO_MODE_FALLBACK, BYO_MODE_OVERRIDE]

# Storage
STORAGE_VERSION = 1

# WebSocket commands
WS_SUBSCRIBE = f"{DOMAIN}/subscribe"
WS_ADD_ITEM = f"{DOMAIN}/add_item"
WS_UPDATE_ITEM = f"{DOMAIN}/update_item"
WS_TOGGLE_BOUGHT = f"{DOMAIN}/toggle_bought"
WS_REMOVE_ITEM = f"{DOMAIN}/remove_item"
WS_CLEAR_BOUGHT = f"{DOMAIN}/clear_bought"
WS_SELECT_CANDIDATE = f"{DOMAIN}/select_candidate"
WS_UNPIN_MATCH = f"{DOMAIN}/unpin_match"
WS_REFRESH = f"{DOMAIN}/refresh"
WS_UPDATE_STORE_OPTIONS = f"{DOMAIN}/update_store_options"
WS_SEARCH_SUGGESTIONS = f"{DOMAIN}/search_suggestions"

# Lookup-as-you-type (native direct stores only)
SUGGESTION_MIN_QUERY_LENGTH = 3
SUGGESTION_DEFAULT_LIMIT = 8
SUGGESTION_MAX_LIMIT = 20
SUGGESTION_TIMEOUT_SECONDS = 6.0
SUGGESTION_COOLDOWN_SECONDS = 60
SUGGESTION_MAX_CACHE_ENTRIES = 100

# Service names
SERVICE_REFRESH_PRICES = "refresh_prices"
SERVICE_CLEAR_BOUGHT = "clear_bought"
SERVICE_PIN_PRODUCT = "pin_product"
SERVICE_MARK_MONTHLY_DISCOUNT_USED = "mark_monthly_discount_used"

WS_SET_MONTHLY_DISCOUNT_TRIP = f"{DOMAIN}/set_monthly_discount_trip"
WS_MARK_MONTHLY_DISCOUNT_USED = f"{DOMAIN}/{SERVICE_MARK_MONTHLY_DISCOUNT_USED}"

# Retailer display names
RETAILER_LABELS: dict[str, str] = {
    "woolworths": "Woolworths",
    "coles": "Coles",
    "aldi": "ALDI",
}
