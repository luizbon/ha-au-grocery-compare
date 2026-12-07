"""Constants for AU Grocery Compare."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "au_grocery_compare"
VERSION = "0.1.1"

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
DEFAULT_MAX_CACHE_ENTRIES = 500
DEFAULT_DEBOUNCE_SECONDS = 0.75

# Ranking modes
RANKING_UNIT_PRICE = "unit_price"
RANKING_PACK_PRICE = "pack_price"
RANKING_MODES = [RANKING_UNIT_PRICE, RANKING_PACK_PRICE]

# BYO per-store modes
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

# Service names
SERVICE_REFRESH_PRICES = "refresh_prices"
SERVICE_CLEAR_BOUGHT = "clear_bought"
SERVICE_PIN_PRODUCT = "pin_product"

# Retailer display names
RETAILER_LABELS: dict[str, str] = {
    "woolworths": "Woolworths",
    "coles": "Coles",
    "aldi": "ALDI",
}
