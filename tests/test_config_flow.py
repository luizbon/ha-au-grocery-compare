"""Tests for AU Grocery Compare Config Flow and Options Flow."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    BYO_MODE_FALLBACK,
    BYO_MODE_NONE,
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
    DOMAIN,
    RANKING_PACK_PRICE,
)


async def test_config_flow_valid_and_validation_errors(hass: HomeAssistant) -> None:
    """Config flow validates 4-digit AU postcode and non-empty store selection."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    # Invalid postcode
    res_bad_pc = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "20A",
            CONF_ENABLED_STORES: ["woolworths", "coles"],
        },
    )
    assert res_bad_pc["type"] is FlowResultType.FORM
    assert res_bad_pc["errors"] == {CONF_POSTCODE: "invalid_postcode"}

    # No stores selected
    res_no_store = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: [],
        },
    )
    assert res_no_store["type"] is FlowResultType.FORM
    assert res_no_store["errors"] == {CONF_ENABLED_STORES: "no_stores_selected"}

    # Valid submission creates entry
    res_ok = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_LIST_NAME: "Weekly Groceries",
            CONF_POSTCODE: "3000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
        },
    )
    assert res_ok["type"] is FlowResultType.CREATE_ENTRY
    assert res_ok["title"] == "Weekly Groceries"
    assert res_ok["data"][CONF_POSTCODE] == "3000"


async def test_options_flow_validates_byo_url_and_preserves_token(hass: HomeAssistant) -> None:
    """Options flow enforces http/https for BYO URL and keeps existing token if blank."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
        },
        options={
            CONF_BYO_ENABLED: True,
            CONF_BYO_URL: "https://example.test/prices",
            CONF_BYO_TOKEN: "existing-secret-token",
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    # Reject non-http(s) URL (SSRF / file scheme guard)
    res_bad_url = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
            CONF_RANKING_MODE: RANKING_PACK_PRICE,
            CONF_CACHE_TTL_HOURS: 24,
            CONF_MAX_CANDIDATES: 6,
            CONF_THROTTLE_SECONDS: 2.0,
            CONF_BYO_ENABLED: True,
            CONF_BYO_URL: "file:///etc/passwd",
            CONF_BYO_TOKEN: "",
            CONF_BYO_WOOLWORTHS_MODE: BYO_MODE_NONE,
            CONF_BYO_COLES_MODE: BYO_MODE_FALLBACK,
            CONF_BYO_ALDI_MODE: BYO_MODE_NONE,
        },
    )
    assert res_bad_url["type"] is FlowResultType.FORM
    assert res_bad_url["errors"] == {CONF_BYO_URL: "invalid_byo_url"}

    # Valid update with blank token preserves existing secret token
    res_ok = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POSTCODE: "4000",
            CONF_ENABLED_STORES: ["woolworths", "coles"],
            CONF_RANKING_MODE: RANKING_PACK_PRICE,
            CONF_CACHE_TTL_HOURS: 24,
            CONF_MAX_CANDIDATES: 6,
            CONF_THROTTLE_SECONDS: 2.0,
            CONF_BYO_ENABLED: True,
            CONF_BYO_URL: "https://example.test/prices-v2",
            CONF_BYO_TOKEN: "",
            CONF_BYO_WOOLWORTHS_MODE: BYO_MODE_NONE,
            CONF_BYO_COLES_MODE: BYO_MODE_FALLBACK,
            CONF_BYO_ALDI_MODE: BYO_MODE_NONE,
        },
    )
    assert res_ok["type"] is FlowResultType.CREATE_ENTRY
    assert res_ok["data"][CONF_POSTCODE] == "4000"
    assert res_ok["data"][CONF_RANKING_MODE] == RANKING_PACK_PRICE
    assert res_ok["data"][CONF_CACHE_TTL_HOURS] == 24
    assert res_ok["data"][CONF_MAX_CANDIDATES] == 6
    assert res_ok["data"][CONF_BYO_TOKEN] == "existing-secret-token"
