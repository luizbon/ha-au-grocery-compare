"""Constants for AU Grocery Compare."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "au_grocery_compare"
VERSION = "0.5.2"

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
CONF_BYO_TOKEN = "byo_token"  # Custom REST bearer token only
CONF_APIFY_TOKEN = "apify_token"  # Apify API token only (also used by Amazon AU)
CONF_CLEAR_APIFY_TOKEN = "clear_apify_token"
CONF_CLEAR_BYO_TOKEN = "clear_byo_token"
CONFIG_ENTRY_VERSION = 2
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

# Amazon AU (optional Apify-backed provider; off unless "amazon" is in the enabled stores)
CONF_AMAZON_ACTOR_ID = "amazon_actor_id"
CONF_AMAZON_DOMAIN = "amazon_domain"
CONF_AMAZON_MAX_ITEMS = "amazon_max_items_per_term"
CONF_AMAZON_EXCLUDE_TERMS = "amazon_exclude_terms"
CONF_AMAZON_SKIP_SPONSORED = "amazon_skip_sponsored"
CONF_AMAZON_FLAG_SHIPPING = "amazon_flag_shipping"
DEFAULT_AMAZON_ACTOR_ID = "gio21~amazon-search"
DEFAULT_AMAZON_DOMAIN = "amazon.com.au"
DEFAULT_AMAZON_MAX_ITEMS = 8
AMAZON_MAX_ITEMS_RANGE = (3, 30)
DEFAULT_AMAZON_SKIP_SPONSORED = True
DEFAULT_AMAZON_FLAG_SHIPPING = True
CONF_AMAZON_ASSUME_PRIME = "amazon_assume_prime"
DEFAULT_AMAZON_ASSUME_PRIME = False
# Amazon search returns non-grocery noise; drop titles containing any of these (editable)
DEFAULT_AMAZON_EXCLUDE_TERMS = (
    "case, cover, charger, cable, adapter, toy, doll, book, dvd, poster, sticker, "
    "decor, costume, game, sample, refill kit, 3d print, phone, laptop, headphone, "
    "supplement, vitamin, protein powder"
)
AMAZON_SHIPPING_NOTE = "Delivery or Prime may apply"
AMAZON_PRIME_NOTE = "Delivery treated as free (Prime)"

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
    "amazon": "Amazon AU",
}

# Deals watch list & monitor
CONF_MONITOR_CHECK_TIME = "monitor_check_time"
CONF_MONITOR_CHECK_DAYS = "monitor_check_days"
CONF_HISTORY_RETENTION_MONTHS = "history_retention_months"
CONF_DEALS_MIN_DISCOUNT_PCT = "deals_min_discount_pct"
CONF_DEALS_MONTHLY_RUN_CAP = "deals_monthly_run_cap"
CONF_DEALS_NOTIFY_SERVICE = "deals_notify_service"
CONF_DEALS_RENOTIFY = "deals_renotify"

DEFAULT_MONITOR_CHECK_TIME = "06:00:00"
DEFAULT_MONITOR_CHECK_DAYS = 1
DEFAULT_HISTORY_RETENTION_MONTHS = 12
MONITOR_CHECK_DAYS_RANGE = (1, 14)
HISTORY_RETENTION_MONTHS_RANGE = (1, 36)
HISTORY_MAX_PRODUCTS = 400
HISTORY_SPARKLINE_POINTS = 60
DAYS_PER_MONTH = 30.4
DEFAULT_DEALS_MIN_DISCOUNT_PCT = 50
DEFAULT_DEALS_MONTHLY_RUN_CAP = 60
DEFAULT_DEALS_RENOTIFY = False
DEALS_MIN_DISCOUNT_PCT_RANGE = (5, 90)
DEALS_MONTHLY_RUN_CAP_MAX = 1000
DEALS_STARTUP_DELAY_SECONDS = 60
# A "was/now" pair this close to 50% off still counts as half price (rounding of shelf prices)
HALF_PRICE_PCT = 50.0
HALF_PRICE_TOLERANCE_PCT = 1.0

DEAL_KIND_HALF_PRICE = "half_price"
DEAL_KIND_DISCOUNT = "discount"
DEAL_KIND_MULTIBUY = "multibuy"

EVENT_DEAL_FOUND = f"{DOMAIN}_deal_found"

WS_ADD_WATCH = f"{DOMAIN}/add_watch"
WS_REMOVE_WATCH = f"{DOMAIN}/remove_watch"
WS_CHECK_DEALS = f"{DOMAIN}/check_deals"
SERVICE_CHECK_DEALS = "check_deals"
