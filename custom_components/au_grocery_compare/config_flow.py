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
from homeassistant.helpers import selector

from .const import (
    BYO_MODE_FALLBACK,
    BYO_MODE_NONE,
    BYO_MODE_OVERRIDE,
    CONF_BYO_ALDI_MODE,
    CONF_BYO_COLES_MODE,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_BYO_WOOLWORTHS_MODE,
    CONF_CACHE_TTL_HOURS,
    CONF_ENABLED_STORES,
    CONF_LIST_NAME,
    CONF_MAX_CANDIDATES,
    CONF_POSTCODE,
    CONF_RANKING_MODE,
    CONF_THROTTLE_SECONDS,
    DEFAULT_CACHE_TTL_HOURS,
    DEFAULT_ENABLED_STORES,
    DEFAULT_LIST_NAME,
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_POSTCODE,
    DEFAULT_RANKING_MODE,
    DEFAULT_THROTTLE_SECONDS,
    DOMAIN,
    RANKING_PACK_PRICE,
    RANKING_UNIT_PRICE,
)

_POSTCODE_RE = re.compile(r"^\d{4}$")

_STORE_OPTIONS = [
    selector.SelectOptionDict(value="woolworths", label="Woolworths"),
    selector.SelectOptionDict(value="coles", label="Coles"),
    selector.SelectOptionDict(value="aldi", label="ALDI"),
]

_RANKING_OPTIONS = [
    selector.SelectOptionDict(value=RANKING_UNIT_PRICE, label="Unit price ($/kg, $/L, $/ea)"),
    selector.SelectOptionDict(value=RANKING_PACK_PRICE, label="Pack price (AUD)"),
]

_BYO_MODE_OPTIONS = [
    selector.SelectOptionDict(value=BYO_MODE_NONE, label="Direct only"),
    selector.SelectOptionDict(value=BYO_MODE_FALLBACK, label="BYO fallback when direct fails"),
    selector.SelectOptionDict(value=BYO_MODE_OVERRIDE, label="Always use BYO endpoint"),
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

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage AU Grocery Compare options."""
        errors: dict[str, str] = {}
        existing_token = str(self._current(CONF_BYO_TOKEN, "")).strip()

        if user_input is not None:
            postcode = str(user_input.get(CONF_POSTCODE, "")).strip()
            enabled_stores = list(user_input.get(CONF_ENABLED_STORES, []))
            byo_enabled = bool(user_input.get(CONF_BYO_ENABLED, False))
            byo_url = str(user_input.get(CONF_BYO_URL, "")).strip()
            raw_token = str(user_input.get(CONF_BYO_TOKEN, "")).strip()

            if not _is_valid_postcode(postcode):
                errors[CONF_POSTCODE] = "invalid_postcode"
            elif not enabled_stores:
                errors[CONF_ENABLED_STORES] = "no_stores_selected"
            elif byo_enabled and (not byo_url or not _is_valid_http_url(byo_url)):
                errors[CONF_BYO_URL] = "invalid_byo_url"
            else:
                saved = {
                    CONF_POSTCODE: postcode,
                    CONF_ENABLED_STORES: enabled_stores,
                    CONF_RANKING_MODE: user_input[CONF_RANKING_MODE],
                    CONF_CACHE_TTL_HOURS: int(user_input[CONF_CACHE_TTL_HOURS]),
                    CONF_MAX_CANDIDATES: int(user_input[CONF_MAX_CANDIDATES]),
                    CONF_THROTTLE_SECONDS: float(user_input[CONF_THROTTLE_SECONDS]),
                    CONF_BYO_ENABLED: byo_enabled,
                    CONF_BYO_URL: byo_url,
                    CONF_BYO_TOKEN: raw_token if raw_token else existing_token,
                    CONF_BYO_WOOLWORTHS_MODE: user_input[CONF_BYO_WOOLWORTHS_MODE],
                    CONF_BYO_COLES_MODE: user_input[CONF_BYO_COLES_MODE],
                    CONF_BYO_ALDI_MODE: user_input[CONF_BYO_ALDI_MODE],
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
                vol.Optional(
                    CONF_BYO_ENABLED,
                    default=defaults.get(
                        CONF_BYO_ENABLED,
                        self._current(CONF_BYO_ENABLED, False),
                    ),
                ): bool,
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
                vol.Optional(
                    CONF_BYO_WOOLWORTHS_MODE,
                    default=defaults.get(
                        CONF_BYO_WOOLWORTHS_MODE,
                        self._current(CONF_BYO_WOOLWORTHS_MODE, BYO_MODE_NONE),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_BYO_MODE_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_BYO_COLES_MODE,
                    default=defaults.get(
                        CONF_BYO_COLES_MODE,
                        self._current(CONF_BYO_COLES_MODE, BYO_MODE_NONE),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_BYO_MODE_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_BYO_ALDI_MODE,
                    default=defaults.get(
                        CONF_BYO_ALDI_MODE,
                        self._current(CONF_BYO_ALDI_MODE, BYO_MODE_NONE),
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_BYO_MODE_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
