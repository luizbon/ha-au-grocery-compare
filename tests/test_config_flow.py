"""Tests for AU Grocery Compare Config Flow and Options Flow."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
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
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
    RANKING_PACK_PRICE,
    RANKING_UNIT_PRICE,
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_WOOLWORTHS_ONLY,
)


async def test_config_flow_valid_and_validation_errors(hass: HomeAssistant) -> None:
    """Config flow validates 4-digit AU postcode and non-empty store selection."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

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


async def test_options_flow_validates_custom_rest_url_and_preserves_token(
    hass: HomeAssistant,
) -> None:
    """Options flow enforces http/https for Custom REST URL and keeps existing token if blank."""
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
            CONF_STORE_DISCOUNTS: {"coles": {"always_on_discount_pct": 5.0}},
        },
    )
    entry.add_to_hass(hass)

    menu = await hass.config_entries.options.async_init(entry.entry_id)
    assert menu["type"] is FlowResultType.MENU
    assert menu["menu_options"] == ["general", "discounts"]
    result = await hass.config_entries.options.async_configure(
        menu["flow_id"], {"next_step_id": "general"}
    )
    assert result["step_id"] == "general"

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
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST,
            CONF_EXTERNAL_ROUTING: ROUTING_BLOCKED_FALLBACK,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 35,
            CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
            CONF_BYO_URL: "file:///etc/passwd",
            CONF_BYO_TOKEN: "",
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
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST,
            CONF_EXTERNAL_ROUTING: ROUTING_BLOCKED_FALLBACK,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 40,
            CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
            CONF_BYO_URL: "https://example.test/prices-v2",
            CONF_BYO_TOKEN: "",
        },
    )
    assert res_ok["type"] is FlowResultType.CREATE_ENTRY
    assert res_ok["data"][CONF_POSTCODE] == "4000"
    assert res_ok["data"][CONF_RANKING_MODE] == RANKING_PACK_PRICE
    assert res_ok["data"][CONF_CACHE_TTL_HOURS] == 24
    assert res_ok["data"][CONF_MAX_CANDIDATES] == 6
    assert res_ok["data"][CONF_EXTERNAL_PROVIDER_MODE] == EXTERNAL_MODE_CUSTOM_REST
    assert res_ok["data"][CONF_EXTERNAL_TIMEOUT_SECONDS] == 40
    assert res_ok["data"][CONF_BYO_TOKEN] == "existing-secret-token"
    assert entry.options[CONF_STORE_DISCOUNTS] == {"coles": {"always_on_discount_pct": 5.0}}


async def test_options_flow_apify_validation_and_actor_normalization(
    hass: HomeAssistant,
) -> None:
    """Options flow validates Apify token & actor ID, normalizing owner/actor -> owner~actor."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
        },
    )
    entry.add_to_hass(hass)

    menu = await hass.config_entries.options.async_init(entry.entry_id)
    assert menu["type"] is FlowResultType.MENU
    assert menu["menu_options"] == ["general", "discounts"]
    result = await hass.config_entries.options.async_configure(
        menu["flow_id"], {"next_step_id": "general"}
    )
    assert result["step_id"] == "general"

    # Invalid actor ID rejected
    res_bad_actor = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
            CONF_RANKING_MODE: RANKING_UNIT_PRICE,
            CONF_CACHE_TTL_HOURS: 12,
            CONF_MAX_CANDIDATES: 5,
            CONF_THROTTLE_SECONDS: 1.5,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 35,
            CONF_APIFY_ACTOR_ID: "../bad/actor",
            CONF_BYO_URL: "",
            CONF_BYO_TOKEN: "apify_test_token",
        },
    )
    assert res_bad_actor["type"] is FlowResultType.FORM
    assert res_bad_actor["errors"] == {CONF_APIFY_ACTOR_ID: "invalid_apify_actor"}

    # Missing token rejected when enabling Apify for the first time
    res_no_token = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
            CONF_RANKING_MODE: RANKING_UNIT_PRICE,
            CONF_CACHE_TTL_HOURS: 12,
            CONF_MAX_CANDIDATES: 5,
            CONF_THROTTLE_SECONDS: 1.5,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 35,
            CONF_APIFY_ACTOR_ID: "serenido/au-supermarket-prices",
            CONF_BYO_URL: "",
            CONF_BYO_TOKEN: "",
        },
    )
    assert res_no_token["type"] is FlowResultType.FORM
    assert res_no_token["errors"] == {CONF_BYO_TOKEN: "missing_api_token"}

    # Valid Apify submission normalizes owner/actor -> owner~actor
    res_ok = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
            CONF_RANKING_MODE: RANKING_UNIT_PRICE,
            CONF_CACHE_TTL_HOURS: 12,
            CONF_MAX_CANDIDATES: 5,
            CONF_THROTTLE_SECONDS: 1.5,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 45,
            CONF_APIFY_ACTOR_ID: "serenido/au-supermarket-prices",
            CONF_BYO_URL: "",
            CONF_BYO_TOKEN: "apify_test_token",
        },
    )
    assert res_ok["type"] is FlowResultType.CREATE_ENTRY
    assert res_ok["data"][CONF_EXTERNAL_PROVIDER_MODE] == EXTERNAL_MODE_APIFY
    assert res_ok["data"][CONF_APIFY_ACTOR_ID] == "serenido~au-supermarket-prices"
    assert res_ok["data"][CONF_EXTERNAL_ROUTING] == ROUTING_WOOLWORTHS_ONLY
    assert res_ok["data"][CONF_EXTERNAL_TIMEOUT_SECONDS] == 45
    assert res_ok["data"][CONF_BYO_TOKEN] == "apify_test_token"


async def test_discount_options_open_legacy_entry_and_validate_per_store(
    hass: HomeAssistant,
) -> None:
    """A v0.1.2 entry exposes disabled defaults and retains its provider options."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={CONF_POSTCODE: "2000"},
        options={CONF_BYO_TOKEN: "example-token", CONF_RANKING_MODE: RANKING_PACK_PRICE},
    )
    entry.add_to_hass(hass)
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    form = await hass.config_entries.options.async_configure(
        menu["flow_id"], {"next_step_id": "discounts"}
    )
    assert form["step_id"] == "discounts"
    retailers = {str(key): section for key, section in form["data_schema"].schema.items()}
    assert set(retailers) == {"woolworths", "coles", "aldi"}
    defaults = retailers["coles"]({})
    assert defaults == {
        "always_on_discount_pct": 0.0,
        "monthly_discount_pct": 0.0,
        "cap_aud": 50.0,
        "min_basket_aud": 150.0,
        "min_savings_aud": 10.0,
        "reset_day": 1.0,
    }
    for invalid in (
        {"always_on_discount_pct": 5.25},
        {"min_basket_aud": float("nan")},
        {"min_savings_aud": float("inf")},
        {"reset_day": 1.5},
    ):
        error = await hass.config_entries.options.async_configure(
            form["flow_id"], {"coles": {**defaults, **invalid}}
        )
        assert error["type"] is FlowResultType.FORM
        assert error["errors"]
        assert CONF_STORE_DISCOUNTS not in entry.options
    for invalid in ({"monthly_discount_pct": 50.1}, {"cap_aud": -1}, {"reset_day": 29}):
        with pytest.raises(InvalidData):
            await hass.config_entries.options.async_configure(
                form["flow_id"], {"coles": {**defaults, **invalid}}
            )

    result = await hass.config_entries.options.async_configure(
        form["flow_id"],
        {
            "coles": {**defaults, "always_on_discount_pct": 5.5, "cap_aud": 0},
            "aldi": {**defaults, "monthly_discount_pct": 10, "reset_day": 28},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_BYO_TOKEN] == "example-token"
    assert entry.options[CONF_RANKING_MODE] == RANKING_PACK_PRICE
    assert entry.data[CONF_POSTCODE] == "2000"
    persisted = entry.options[CONF_STORE_DISCOUNTS]
    assert persisted["coles"]["always_on_discount_pct"] == 5.5
    assert persisted["coles"]["cap_aud"] == 0
    assert persisted["aldi"]["monthly_discount_pct"] == 10
    assert persisted["aldi"]["reset_day"] == 28
