"""Config Flow and Options Flow for AU Grocery Compare."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (
    AMAZON_MAX_ITEMS_RANGE,
    CONF_AMAZON_ACTOR_ID,
    CONF_AMAZON_ASSUME_PRIME,
    CONF_AMAZON_DOMAIN,
    CONF_AMAZON_EXCLUDE_TERMS,
    CONF_AMAZON_FLAG_SHIPPING,
    CONF_AMAZON_MAX_ITEMS,
    CONF_AMAZON_SKIP_SPONSORED,
    CONF_APIFY_ACTOR_ID,
    CONF_APIFY_TOKEN,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_CACHE_TTL_HOURS,
    CONF_CLEAR_APIFY_TOKEN,
    CONF_CLEAR_BYO_TOKEN,
    CONF_DEALS_MIN_DISCOUNT_PCT,
    CONF_DEALS_MONTHLY_RUN_CAP,
    CONF_DEALS_NOTIFY_SERVICE,
    CONF_DEALS_RENOTIFY,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_EXTERNAL_TIMEOUT_SECONDS,
    CONF_HISTORY_RETENTION_MONTHS,
    CONF_LIST_NAME,
    CONF_MAX_CANDIDATES,
    CONF_MONITOR_CHECK_DAYS,
    CONF_MONITOR_CHECK_TIME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    CONFIG_ENTRY_VERSION,
    DEALS_MIN_DISCOUNT_PCT_RANGE,
    DEALS_MONTHLY_RUN_CAP_MAX,
    DEFAULT_AMAZON_ACTOR_ID,
    DEFAULT_AMAZON_ASSUME_PRIME,
    DEFAULT_AMAZON_DOMAIN,
    DEFAULT_AMAZON_EXCLUDE_TERMS,
    DEFAULT_AMAZON_FLAG_SHIPPING,
    DEFAULT_AMAZON_MAX_ITEMS,
    DEFAULT_AMAZON_SKIP_SPONSORED,
    DEFAULT_APIFY_ACTOR_ID,
    DEFAULT_CACHE_TTL_HOURS,
    DEFAULT_DEALS_MIN_DISCOUNT_PCT,
    DEFAULT_DEALS_MONTHLY_RUN_CAP,
    DEFAULT_DEALS_RENOTIFY,
    DEFAULT_ENABLED_STORES,
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    DEFAULT_HISTORY_RETENTION_MONTHS,
    DEFAULT_LIST_NAME,
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_MONITOR_CHECK_DAYS,
    DEFAULT_MONITOR_CHECK_TIME,
    DEFAULT_POSTCODE,
    DEFAULT_THROTTLE_SECONDS,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
    EXTERNAL_MODE_DISABLED,
    HISTORY_RETENTION_MONTHS_RANGE,
    MONITOR_CHECK_DAYS_RANGE,
    ROUTING_ALL_ENABLED,
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_WOOLWORTHS_ONLY,
)
from .providers import normalize_apify_actor_id
from .store_options import is_valid_postcode

_APIFY_SETUP_URL = "https://github.com/luizbon/ha-au-grocery-compare#set-up-apify"

_STORE_OPTIONS = [
    selector.SelectOptionDict(value="woolworths", label="Woolworths"),
    selector.SelectOptionDict(value="coles", label="Coles"),
    selector.SelectOptionDict(value="aldi", label="ALDI"),
    selector.SelectOptionDict(value="amazon", label="Amazon AU (needs Apify token)"),
]

_EXTERNAL_MODE_OPTIONS = [
    selector.SelectOptionDict(value=EXTERNAL_MODE_DISABLED, label="Disabled (direct lookups only)"),
    selector.SelectOptionDict(value=EXTERNAL_MODE_APIFY, label="Apify (native API v2 token)"),
    selector.SelectOptionDict(value=EXTERNAL_MODE_CUSTOM_REST, label="Custom REST endpoint"),
]

_ROUTING_OPTIONS = [
    selector.SelectOptionDict(
        value=ROUTING_WOOLWORTHS_ONLY,
        label="Woolworths only (keeps ALDI & Coles free/direct)",
    ),
    selector.SelectOptionDict(
        value=ROUTING_BLOCKED_FALLBACK,
        label="Blocked fallback (use only when direct is blocked/rate-limited)",
    ),
    selector.SelectOptionDict(
        value=ROUTING_ALL_ENABLED,
        label="All enabled stores",
    ),
]


MONITOR_SECTION = "monitor"
AMAZON_SECTION = "amazon"
_NOTIFY_SERVICE_RE = re.compile(r"^notify\.[a-z0-9_]+$")


def _number(low: float, high: float, unit: str = "") -> selector.NumberSelector:
    unit_config = {"unit_of_measurement": unit} if unit else {}
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low, max=high, step=1, mode=selector.NumberSelectorMode.BOX, **unit_config
        )
    )


def _provider_errors(
    ext_mode: str, actor: str | None, apify_token: str, byo_url: str, notify_service: str
) -> dict[str, str]:
    """First validation problem in the options form, keyed by field."""
    if ext_mode == EXTERNAL_MODE_APIFY and not actor:
        return {CONF_APIFY_ACTOR_ID: "invalid_apify_actor"}
    if ext_mode == EXTERNAL_MODE_APIFY and not apify_token:
        return {CONF_APIFY_TOKEN: "missing_api_token"}
    if ext_mode == EXTERNAL_MODE_CUSTOM_REST and (not byo_url or not _is_valid_http_url(byo_url)):
        return {CONF_BYO_URL: "invalid_byo_url"}
    if notify_service and not _NOTIFY_SERVICE_RE.fullmatch(notify_service):
        return {MONITOR_SECTION: "invalid_notify_service"}
    return {}


def _is_valid_http_url(value: str) -> bool:
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class AuGroceryCompareConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup config flow for AU Grocery Compare."""

    VERSION = CONFIG_ENTRY_VERSION

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial user step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            list_name = str(user_input.get(CONF_LIST_NAME, DEFAULT_LIST_NAME)).strip()
            postcode = str(user_input.get(CONF_POSTCODE, "")).strip()
            enabled_stores = list(user_input.get(CONF_ENABLED_STORES, []))

            if not is_valid_postcode(postcode):
                errors[CONF_POSTCODE] = "invalid_postcode"
            elif not enabled_stores:
                errors[CONF_ENABLED_STORES] = "no_stores_selected"
            else:
                title = list_name or DEFAULT_LIST_NAME
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_LIST_NAME: title,
                        CONF_POSTCODE: postcode,
                        CONF_ENABLED_STORES: enabled_stores,
                    },
                )

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_LIST_NAME,
                    default=defaults.get(CONF_LIST_NAME, DEFAULT_LIST_NAME),
                ): str,
                vol.Required(
                    CONF_POSTCODE,
                    default=defaults.get(CONF_POSTCODE, DEFAULT_POSTCODE),
                ): str,
                vol.Required(
                    CONF_ENABLED_STORES,
                    default=defaults.get(CONF_ENABLED_STORES, DEFAULT_ENABLED_STORES),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_STORE_OPTIONS,
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"apify_setup_url": _APIFY_SETUP_URL},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AuGroceryCompareOptionsFlow:
        """Return the options flow handler."""
        return AuGroceryCompareOptionsFlow()


class AuGroceryCompareOptionsFlow(OptionsFlowWithReload):
    """Handle runtime options for AU Grocery Compare."""

    def _current(self, key: str, default: Any) -> Any:
        if key in self.config_entry.options:
            return self.config_entry.options[key]
        if key in self.config_entry.data:
            return self.config_entry.data[key]
        return default

    def _resolve_token(self, user_input: dict[str, Any], key: str, clear_key: str) -> str:
        """New token if typed, '' if cleared, else the saved one (each service has its own)."""
        if user_input.get(clear_key):
            return ""
        typed = str(user_input.get(key, "")).strip()
        return typed or str(self._current(key, "")).strip()

    def _current_external_mode(self) -> str:
        explicit = self._current(CONF_EXTERNAL_PROVIDER_MODE, None)
        if explicit in (EXTERNAL_MODE_DISABLED, EXTERNAL_MODE_APIFY, EXTERNAL_MODE_CUSTOM_REST):
            return str(explicit)
        if (
            bool(self._current(CONF_BYO_ENABLED, False))
            and str(self._current(CONF_BYO_URL, "")).strip()
        ):
            return EXTERNAL_MODE_CUSTOM_REST
        return EXTERNAL_MODE_DISABLED

    def _monitor_settings(self, monitor: dict[str, Any], notify_service: str) -> dict[str, Any]:
        """Validated monitor options, falling back to what is saved."""

        def pick(key: str, default: Any) -> Any:
            return monitor.get(key, self._current(key, default))

        return {
            CONF_MONITOR_CHECK_TIME: str(pick(CONF_MONITOR_CHECK_TIME, DEFAULT_MONITOR_CHECK_TIME)),
            CONF_MONITOR_CHECK_DAYS: int(pick(CONF_MONITOR_CHECK_DAYS, DEFAULT_MONITOR_CHECK_DAYS)),
            CONF_DEALS_MIN_DISCOUNT_PCT: int(
                pick(CONF_DEALS_MIN_DISCOUNT_PCT, DEFAULT_DEALS_MIN_DISCOUNT_PCT)
            ),
            CONF_DEALS_MONTHLY_RUN_CAP: int(
                pick(CONF_DEALS_MONTHLY_RUN_CAP, DEFAULT_DEALS_MONTHLY_RUN_CAP)
            ),
            CONF_HISTORY_RETENTION_MONTHS: int(
                pick(CONF_HISTORY_RETENTION_MONTHS, DEFAULT_HISTORY_RETENTION_MONTHS)
            ),
            CONF_DEALS_NOTIFY_SERVICE: notify_service,
            CONF_DEALS_RENOTIFY: bool(pick(CONF_DEALS_RENOTIFY, DEFAULT_DEALS_RENOTIFY)),
        }

    def _monitor_schema(self) -> vol.Schema:
        def cur(key: str, default: Any) -> Any:
            return self._current(key, default)

        return vol.Schema(
            {
                vol.Required(
                    CONF_MONITOR_CHECK_TIME,
                    default=cur(CONF_MONITOR_CHECK_TIME, DEFAULT_MONITOR_CHECK_TIME),
                ): selector.TimeSelector(),
                vol.Required(
                    CONF_MONITOR_CHECK_DAYS,
                    default=cur(CONF_MONITOR_CHECK_DAYS, DEFAULT_MONITOR_CHECK_DAYS),
                ): _number(*MONITOR_CHECK_DAYS_RANGE, "d"),
                vol.Required(
                    CONF_DEALS_MIN_DISCOUNT_PCT,
                    default=cur(CONF_DEALS_MIN_DISCOUNT_PCT, DEFAULT_DEALS_MIN_DISCOUNT_PCT),
                ): _number(*DEALS_MIN_DISCOUNT_PCT_RANGE, "%"),
                vol.Required(
                    CONF_DEALS_MONTHLY_RUN_CAP,
                    default=cur(CONF_DEALS_MONTHLY_RUN_CAP, DEFAULT_DEALS_MONTHLY_RUN_CAP),
                ): _number(0, DEALS_MONTHLY_RUN_CAP_MAX),
                vol.Required(
                    CONF_HISTORY_RETENTION_MONTHS,
                    default=cur(CONF_HISTORY_RETENTION_MONTHS, DEFAULT_HISTORY_RETENTION_MONTHS),
                ): _number(*HISTORY_RETENTION_MONTHS_RANGE, "mo"),
                vol.Optional(
                    CONF_DEALS_NOTIFY_SERVICE,
                    default=cur(CONF_DEALS_NOTIFY_SERVICE, ""),
                ): str,
                vol.Required(
                    CONF_DEALS_RENOTIFY,
                    default=cur(CONF_DEALS_RENOTIFY, DEFAULT_DEALS_RENOTIFY),
                ): bool,
            }
        )

    def _amazon_settings(self, amazon: dict[str, Any]) -> dict[str, Any]:
        """Validated Amazon AU options, falling back to what is saved."""

        def pick(key: str, default: Any) -> Any:
            return amazon.get(key, self._current(key, default))

        actor = normalize_apify_actor_id(str(pick(CONF_AMAZON_ACTOR_ID, DEFAULT_AMAZON_ACTOR_ID)))
        return {
            CONF_AMAZON_ACTOR_ID: actor or DEFAULT_AMAZON_ACTOR_ID,
            CONF_AMAZON_DOMAIN: str(pick(CONF_AMAZON_DOMAIN, DEFAULT_AMAZON_DOMAIN)).strip(),
            CONF_AMAZON_MAX_ITEMS: int(pick(CONF_AMAZON_MAX_ITEMS, DEFAULT_AMAZON_MAX_ITEMS)),
            CONF_AMAZON_EXCLUDE_TERMS: str(
                pick(CONF_AMAZON_EXCLUDE_TERMS, DEFAULT_AMAZON_EXCLUDE_TERMS)
            ),
            CONF_AMAZON_SKIP_SPONSORED: bool(
                pick(CONF_AMAZON_SKIP_SPONSORED, DEFAULT_AMAZON_SKIP_SPONSORED)
            ),
            CONF_AMAZON_FLAG_SHIPPING: bool(
                pick(CONF_AMAZON_FLAG_SHIPPING, DEFAULT_AMAZON_FLAG_SHIPPING)
            ),
            CONF_AMAZON_ASSUME_PRIME: bool(
                pick(CONF_AMAZON_ASSUME_PRIME, DEFAULT_AMAZON_ASSUME_PRIME)
            ),
        }

    def _amazon_schema(self) -> vol.Schema:
        def cur(key: str, default: Any) -> Any:
            return self._current(key, default)

        return vol.Schema(
            {
                vol.Required(
                    CONF_AMAZON_ACTOR_ID, default=cur(CONF_AMAZON_ACTOR_ID, DEFAULT_AMAZON_ACTOR_ID)
                ): str,
                vol.Required(
                    CONF_AMAZON_DOMAIN, default=cur(CONF_AMAZON_DOMAIN, DEFAULT_AMAZON_DOMAIN)
                ): str,
                vol.Required(
                    CONF_AMAZON_MAX_ITEMS,
                    default=cur(CONF_AMAZON_MAX_ITEMS, DEFAULT_AMAZON_MAX_ITEMS),
                ): _number(*AMAZON_MAX_ITEMS_RANGE),
                vol.Optional(
                    CONF_AMAZON_EXCLUDE_TERMS,
                    default=cur(CONF_AMAZON_EXCLUDE_TERMS, DEFAULT_AMAZON_EXCLUDE_TERMS),
                ): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
                vol.Required(
                    CONF_AMAZON_SKIP_SPONSORED,
                    default=cur(CONF_AMAZON_SKIP_SPONSORED, DEFAULT_AMAZON_SKIP_SPONSORED),
                ): bool,
                vol.Required(
                    CONF_AMAZON_FLAG_SHIPPING,
                    default=cur(CONF_AMAZON_FLAG_SHIPPING, DEFAULT_AMAZON_FLAG_SHIPPING),
                ): bool,
                vol.Required(
                    CONF_AMAZON_ASSUME_PRIME,
                    default=cur(CONF_AMAZON_ASSUME_PRIME, DEFAULT_AMAZON_ASSUME_PRIME),
                ): bool,
            }
        )

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage provider, secret and caching settings (store options live on the card)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            ext_mode = str(user_input.get(CONF_EXTERNAL_PROVIDER_MODE, EXTERNAL_MODE_DISABLED))
            ext_routing = str(user_input.get(CONF_EXTERNAL_ROUTING, ROUTING_WOOLWORTHS_ONLY))
            ext_timeout = int(
                user_input.get(CONF_EXTERNAL_TIMEOUT_SECONDS, DEFAULT_EXTERNAL_TIMEOUT_SECONDS)
            )
            raw_actor = str(user_input.get(CONF_APIFY_ACTOR_ID, DEFAULT_APIFY_ACTOR_ID)).strip()
            byo_url = str(user_input.get(CONF_BYO_URL, "")).strip()
            apify_token = self._resolve_token(user_input, CONF_APIFY_TOKEN, CONF_CLEAR_APIFY_TOKEN)
            byo_token = self._resolve_token(user_input, CONF_BYO_TOKEN, CONF_CLEAR_BYO_TOKEN)

            normalized_actor = normalize_apify_actor_id(raw_actor)
            monitor = user_input.get(MONITOR_SECTION, {})
            notify_service = str(monitor.get(CONF_DEALS_NOTIFY_SERVICE, "")).strip()

            amazon = user_input.get(AMAZON_SECTION, {})
            errors = _provider_errors(
                ext_mode, normalized_actor, apify_token, byo_url, notify_service
            )
            amazon_actor = amazon.get(CONF_AMAZON_ACTOR_ID)
            if not errors and amazon_actor and not normalize_apify_actor_id(str(amazon_actor)):
                errors = {AMAZON_SECTION: "invalid_apify_actor"}
            if not errors:
                saved = {
                    **self.config_entry.options,
                    CONF_CACHE_TTL_HOURS: int(user_input[CONF_CACHE_TTL_HOURS]),
                    CONF_MAX_CANDIDATES: int(user_input[CONF_MAX_CANDIDATES]),
                    CONF_THROTTLE_SECONDS: float(user_input[CONF_THROTTLE_SECONDS]),
                    CONF_EXTERNAL_PROVIDER_MODE: ext_mode,
                    CONF_EXTERNAL_ROUTING: ext_routing,
                    CONF_EXTERNAL_TIMEOUT_SECONDS: ext_timeout,
                    CONF_APIFY_ACTOR_ID: normalized_actor or DEFAULT_APIFY_ACTOR_ID,
                    CONF_BYO_ENABLED: ext_mode != EXTERNAL_MODE_DISABLED,
                    CONF_BYO_URL: byo_url,
                    CONF_APIFY_TOKEN: apify_token,
                    CONF_BYO_TOKEN: byo_token,
                    **self._monitor_settings(monitor, notify_service),
                    **self._amazon_settings(amazon),
                }
                return self.async_create_entry(title="", data=saved)

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_CACHE_TTL_HOURS,
                    default=defaults.get(
                        CONF_CACHE_TTL_HOURS,
                        self._current(CONF_CACHE_TTL_HOURS, DEFAULT_CACHE_TTL_HOURS),
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1,
                        max=72,
                        step=1,
                        unit_of_measurement="h",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_MAX_CANDIDATES,
                    default=defaults.get(
                        CONF_MAX_CANDIDATES,
                        self._current(CONF_MAX_CANDIDATES, DEFAULT_MAX_CANDIDATES),
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=3,
                        max=10,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_THROTTLE_SECONDS,
                    default=defaults.get(
                        CONF_THROTTLE_SECONDS,
                        self._current(CONF_THROTTLE_SECONDS, DEFAULT_THROTTLE_SECONDS),
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.5,
                        max=10.0,
                        step=0.1,
                        unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_EXTERNAL_PROVIDER_MODE,
                    default=defaults.get(
                        CONF_EXTERNAL_PROVIDER_MODE,
                        self._current_external_mode(),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_EXTERNAL_MODE_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_EXTERNAL_ROUTING,
                    default=defaults.get(
                        CONF_EXTERNAL_ROUTING,
                        self._current(CONF_EXTERNAL_ROUTING, ROUTING_WOOLWORTHS_ONLY),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_ROUTING_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_EXTERNAL_TIMEOUT_SECONDS,
                    default=defaults.get(
                        CONF_EXTERNAL_TIMEOUT_SECONDS,
                        self._current(
                            CONF_EXTERNAL_TIMEOUT_SECONDS, DEFAULT_EXTERNAL_TIMEOUT_SECONDS
                        ),
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=10,
                        max=90,
                        step=1,
                        unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_APIFY_ACTOR_ID,
                    default=defaults.get(
                        CONF_APIFY_ACTOR_ID,
                        self._current(CONF_APIFY_ACTOR_ID, DEFAULT_APIFY_ACTOR_ID),
                    ),
                ): str,
                vol.Optional(
                    CONF_BYO_URL,
                    default=defaults.get(
                        CONF_BYO_URL,
                        self._current(CONF_BYO_URL, ""),
                    ),
                ): str,
                vol.Optional(CONF_APIFY_TOKEN, default=""): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_CLEAR_APIFY_TOKEN, default=False): bool,
                vol.Optional(CONF_BYO_TOKEN, default=""): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_CLEAR_BYO_TOKEN, default=False): bool,
                vol.Optional(MONITOR_SECTION): section(self._monitor_schema(), {"collapsed": True}),
                vol.Optional(AMAZON_SECTION): section(self._amazon_schema(), {"collapsed": True}),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
            description_placeholders={"apify_setup_url": _APIFY_SETUP_URL},
        )
