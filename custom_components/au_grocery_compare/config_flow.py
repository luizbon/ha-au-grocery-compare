"""Config Flow and Options Flow for AU Grocery Compare."""

from __future__ import annotations

import re
from dataclasses import asdict
from math import isfinite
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
    CONF_APIFY_ACTOR_ID,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_CACHE_TTL_HOURS,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_EXTERNAL_TIMEOUT_SECONDS,
    CONF_LIST_NAME,
    CONF_MAX_CANDIDATES,
    CONF_POSTCODE,
    CONF_RANKING_MODE,
    CONF_STORE_DISCOUNTS,
    CONF_THROTTLE_SECONDS,
    DEFAULT_APIFY_ACTOR_ID,
    DEFAULT_CACHE_TTL_HOURS,
    DEFAULT_ENABLED_STORES,
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    DEFAULT_LIST_NAME,
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_POSTCODE,
    DEFAULT_RANKING_MODE,
    DEFAULT_THROTTLE_SECONDS,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
    EXTERNAL_MODE_DISABLED,
    RANKING_PACK_PRICE,
    RANKING_UNIT_PRICE,
    ROUTING_ALL_ENABLED,
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_WOOLWORTHS_ONLY,
)
from .models import ALL_RETAILERS, StoreDiscount
from .providers import normalize_apify_actor_id

_POSTCODE_RE = re.compile(r"^\d{4}$")

_DISCOUNT_FIELDS = {
    "always_on_discount_pct": (0, 50, 0.5, "%"),
    "monthly_discount_pct": (0, 50, 0.5, "%"),
    "cap_aud": (0, None, 0.01, "AUD"),
    "min_basket_aud": (0, None, 0.01, "AUD"),
    "min_savings_aud": (0, None, 0.01, "AUD"),
    "reset_day": (1, 28, 1, None),
}

_STORE_OPTIONS = [
    selector.SelectOptionDict(value="woolworths", label="Woolworths"),
    selector.SelectOptionDict(value="coles", label="Coles"),
    selector.SelectOptionDict(value="aldi", label="ALDI"),
]

_RANKING_OPTIONS = [
    selector.SelectOptionDict(value=RANKING_UNIT_PRICE, label="Unit price ($/kg, $/L, $/ea)"),
    selector.SelectOptionDict(value=RANKING_PACK_PRICE, label="Pack price (AUD)"),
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


def _is_valid_postcode(value: str) -> bool:
    return bool(_POSTCODE_RE.fullmatch(value.strip()))


def _is_valid_http_url(value: str) -> bool:
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class AuGroceryCompareConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup config flow for AU Grocery Compare."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial user step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            list_name = str(user_input.get(CONF_LIST_NAME, DEFAULT_LIST_NAME)).strip()
            postcode = str(user_input.get(CONF_POSTCODE, "")).strip()
            enabled_stores = list(user_input.get(CONF_ENABLED_STORES, []))

            if not _is_valid_postcode(postcode):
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
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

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

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose which options to edit."""
        return self.async_show_menu(step_id="init", menu_options=["general", "discounts"])

    async def async_step_discounts(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure the discounts that apply to each store."""
        existing = self.config_entry.options.get(CONF_STORE_DISCOUNTS, {})
        defaults = asdict(StoreDiscount())
        errors: dict[str, str] = {}
        if user_input is not None:
            saved = {}
            for retailer, inputs in user_input.items():
                values = {**defaults, **existing.get(retailer, {}), **inputs}
                for key, (minimum, maximum, step, _) in _DISCOUNT_FIELDS.items():
                    value = values[key]
                    if (
                        not isfinite(value)
                        or value < minimum
                        or (maximum is not None and value > maximum)
                        or (step >= 0.5 and value % step != 0)
                    ):
                        errors["base"] = "invalid_discount"
                if not errors:
                    values["reset_day"] = int(values["reset_day"])
                    saved[retailer] = values
            if not errors:
                return self.async_create_entry(
                    title="",
                    data={**self.config_entry.options, CONF_STORE_DISCOUNTS: {**existing, **saved}},
                )

        sections = {}
        for retailer in ALL_RETAILERS:
            values = {
                **defaults,
                **existing.get(retailer, {}),
                **(user_input or {}).get(retailer, {}),
            }
            fields = {}
            for key, (minimum, maximum, step, unit) in _DISCOUNT_FIELDS.items():
                config = selector.NumberSelectorConfig(
                    min=minimum, step=step, mode=selector.NumberSelectorMode.BOX
                )
                if maximum is not None:
                    config["max"] = maximum
                if unit is not None:
                    config["unit_of_measurement"] = unit
                fields[vol.Required(key, default=values[key])] = selector.NumberSelector(config)
            sections[vol.Optional(str(retailer))] = section(vol.Schema(fields), {"collapsed": True})
        return self.async_show_form(
            step_id="discounts", data_schema=vol.Schema(sections), errors=errors
        )

    async def async_step_general(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage AU Grocery Compare options."""
        errors: dict[str, str] = {}
        existing_token = str(self._current(CONF_BYO_TOKEN, "")).strip()

        if user_input is not None:
            postcode = str(user_input.get(CONF_POSTCODE, "")).strip()
            enabled_stores = list(user_input.get(CONF_ENABLED_STORES, []))
            ext_mode = str(user_input.get(CONF_EXTERNAL_PROVIDER_MODE, EXTERNAL_MODE_DISABLED))
            ext_routing = str(user_input.get(CONF_EXTERNAL_ROUTING, ROUTING_WOOLWORTHS_ONLY))
            ext_timeout = int(
                user_input.get(CONF_EXTERNAL_TIMEOUT_SECONDS, DEFAULT_EXTERNAL_TIMEOUT_SECONDS)
            )
            raw_actor = str(user_input.get(CONF_APIFY_ACTOR_ID, DEFAULT_APIFY_ACTOR_ID)).strip()
            byo_url = str(user_input.get(CONF_BYO_URL, "")).strip()
            raw_token = str(user_input.get(CONF_BYO_TOKEN, "")).strip()
            effective_token = raw_token if raw_token else existing_token

            normalized_actor = normalize_apify_actor_id(raw_actor)

            if not _is_valid_postcode(postcode):
                errors[CONF_POSTCODE] = "invalid_postcode"
            elif not enabled_stores:
                errors[CONF_ENABLED_STORES] = "no_stores_selected"
            elif ext_mode == EXTERNAL_MODE_APIFY and not normalized_actor:
                errors[CONF_APIFY_ACTOR_ID] = "invalid_apify_actor"
            elif ext_mode == EXTERNAL_MODE_APIFY and not effective_token:
                errors[CONF_BYO_TOKEN] = "missing_api_token"
            elif ext_mode == EXTERNAL_MODE_CUSTOM_REST and (
                not byo_url or not _is_valid_http_url(byo_url)
            ):
                errors[CONF_BYO_URL] = "invalid_byo_url"
            else:
                saved = {
                    **self.config_entry.options,
                    CONF_POSTCODE: postcode,
                    CONF_ENABLED_STORES: enabled_stores,
                    CONF_RANKING_MODE: user_input[CONF_RANKING_MODE],
                    CONF_CACHE_TTL_HOURS: int(user_input[CONF_CACHE_TTL_HOURS]),
                    CONF_MAX_CANDIDATES: int(user_input[CONF_MAX_CANDIDATES]),
                    CONF_THROTTLE_SECONDS: float(user_input[CONF_THROTTLE_SECONDS]),
                    CONF_EXTERNAL_PROVIDER_MODE: ext_mode,
                    CONF_EXTERNAL_ROUTING: ext_routing,
                    CONF_EXTERNAL_TIMEOUT_SECONDS: ext_timeout,
                    CONF_APIFY_ACTOR_ID: normalized_actor or DEFAULT_APIFY_ACTOR_ID,
                    CONF_BYO_ENABLED: ext_mode != EXTERNAL_MODE_DISABLED,
                    CONF_BYO_URL: byo_url,
                    CONF_BYO_TOKEN: effective_token,
                }
                return self.async_create_entry(title="", data=saved)

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_POSTCODE,
                    default=defaults.get(
                        CONF_POSTCODE, self._current(CONF_POSTCODE, DEFAULT_POSTCODE)
                    ),
                ): str,
                vol.Required(
                    CONF_ENABLED_STORES,
                    default=defaults.get(
                        CONF_ENABLED_STORES,
                        self._current(CONF_ENABLED_STORES, DEFAULT_ENABLED_STORES),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_STORE_OPTIONS,
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(
                    CONF_RANKING_MODE,
                    default=defaults.get(
                        CONF_RANKING_MODE,
                        self._current(CONF_RANKING_MODE, DEFAULT_RANKING_MODE),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_RANKING_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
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
                vol.Optional(
                    CONF_BYO_TOKEN,
                    default="",
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="general", data_schema=schema, errors=errors)
