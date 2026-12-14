"""Tests for AU Grocery Compare Config Flow and Options Flow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    CONF_APIFY_ACTOR_ID,
    CONF_APIFY_TOKEN,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_CACHE_TTL_HOURS,
    CONF_CLEAR_APIFY_TOKEN,
    CONF_CLEAR_BYO_TOKEN,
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
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_WOOLWORTHS_ONLY,
)

COMPONENT = Path(__file__).parent.parent / "custom_components" / "au_grocery_compare"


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

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    # Reject non-http(s) URL (SSRF / file scheme guard)
    res_bad_url = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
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

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    # Invalid actor ID rejected
    res_bad_actor = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_CACHE_TTL_HOURS: 12,
            CONF_MAX_CANDIDATES: 5,
            CONF_THROTTLE_SECONDS: 1.5,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 35,
            CONF_APIFY_ACTOR_ID: "../bad/actor",
            CONF_BYO_URL: "",
            CONF_APIFY_TOKEN: "apify_test_token",
        },
    )
    assert res_bad_actor["type"] is FlowResultType.FORM
    assert res_bad_actor["errors"] == {CONF_APIFY_ACTOR_ID: "invalid_apify_actor"}

    # Missing token rejected when enabling Apify for the first time
    res_no_token = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_CACHE_TTL_HOURS: 12,
            CONF_MAX_CANDIDATES: 5,
            CONF_THROTTLE_SECONDS: 1.5,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 35,
            CONF_APIFY_ACTOR_ID: "serenido/au-supermarket-prices",
            CONF_BYO_URL: "",
            CONF_APIFY_TOKEN: "",
        },
    )
    assert res_no_token["type"] is FlowResultType.FORM
    assert res_no_token["errors"] == {CONF_APIFY_TOKEN: "missing_api_token"}

    # Valid Apify submission normalizes owner/actor -> owner~actor
    res_ok = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_CACHE_TTL_HOURS: 12,
            CONF_MAX_CANDIDATES: 5,
            CONF_THROTTLE_SECONDS: 1.5,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 45,
            CONF_APIFY_ACTOR_ID: "serenido/au-supermarket-prices",
            CONF_BYO_URL: "",
            CONF_APIFY_TOKEN: "apify_test_token",
        },
    )
    assert res_ok["type"] is FlowResultType.CREATE_ENTRY
    assert res_ok["data"][CONF_EXTERNAL_PROVIDER_MODE] == EXTERNAL_MODE_APIFY
    assert res_ok["data"][CONF_APIFY_ACTOR_ID] == "serenido~au-supermarket-prices"
    assert res_ok["data"][CONF_EXTERNAL_ROUTING] == ROUTING_WOOLWORTHS_ONLY
    assert res_ok["data"][CONF_EXTERNAL_TIMEOUT_SECONDS] == 45
    assert res_ok["data"][CONF_APIFY_TOKEN] == "apify_test_token"


async def test_options_flow_holds_backend_settings_only_and_keeps_store_options(
    hass: HomeAssistant,
) -> None:
    """Store options moved to the card; saving provider settings must not lose them."""
    store_options = {
        CONF_POSTCODE: "3000",
        CONF_ENABLED_STORES: ["coles", "aldi"],
        CONF_RANKING_MODE: RANKING_PACK_PRICE,
        CONF_STORE_DISCOUNTS: {"coles": {"always_on_discount_pct": 5.0}},
    }
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, options=dict(store_options))
    entry.add_to_hass(hass)

    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert {str(key) for key in form["data_schema"].schema} == {
        CONF_CACHE_TTL_HOURS,
        CONF_MAX_CANDIDATES,
        CONF_THROTTLE_SECONDS,
        CONF_EXTERNAL_PROVIDER_MODE,
        CONF_EXTERNAL_ROUTING,
        CONF_EXTERNAL_TIMEOUT_SECONDS,
        CONF_APIFY_ACTOR_ID,
        CONF_BYO_URL,
        CONF_BYO_TOKEN,
        CONF_APIFY_TOKEN,
        CONF_CLEAR_APIFY_TOKEN,
        CONF_CLEAR_BYO_TOKEN,
        "monitor",
        "amazon",
    }
    result = await hass.config_entries.options.async_configure(form["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert {key: entry.options[key] for key in store_options} == store_options


@pytest.mark.parametrize("filename", ["strings.json", "translations/en.json"])
def test_options_translations_match_the_single_step(filename: str) -> None:
    """No translations are left behind for the removed menu and discount steps."""
    options = json.loads((COMPONENT / filename).read_text(encoding="utf-8"))["options"]
    assert set(options["step"]) == {"init"}
    assert set(options["step"]["init"]["data"]) == {
        "cache_ttl_hours",
        "max_candidates",
        "throttle_seconds",
        "external_provider_mode",
        "external_routing",
        "external_timeout_seconds",
        "apify_actor_id",
        "byo_url",
        "byo_token",
        "apify_token",
        "clear_apify_token",
        "clear_byo_token",
    }
    assert set(options["step"]["init"]["sections"]["monitor"]["data"]) == {
        "monitor_check_time",
        "monitor_check_days",
        "deals_min_discount_pct",
        "deals_monthly_run_cap",
        "history_retention_months",
        "deals_notify_service",
        "deals_renotify",
    }
    assert set(options["step"]["init"]["sections"]["amazon"]["data"]) == {
        "amazon_actor_id",
        "amazon_domain",
        "amazon_max_items_per_term",
        "amazon_exclude_terms",
        "amazon_skip_sponsored",
        "amazon_flag_shipping",
        "amazon_assume_prime",
    }
    assert set(options["error"]) == {
        "invalid_apify_actor",
        "missing_api_token",
        "invalid_byo_url",
        "invalid_notify_service",
    }


async def test_options_flow_monitor_section_defaults_validation_and_save(
    hass: HomeAssistant,
) -> None:
    """Monitor settings default sensibly, validate the notify service and persist."""
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={}, options={})
    entry.add_to_hass(hass)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    base = {
        "cache_ttl_hours": 12,
        "max_candidates": 5,
        "throttle_seconds": 1.5,
        "external_provider_mode": "disabled",
        "external_routing": "woolworths_only",
        "external_timeout_seconds": 35,
    }

    defaults = await hass.config_entries.options.async_configure(form["flow_id"], dict(base))
    assert defaults["type"] is FlowResultType.CREATE_ENTRY
    assert defaults["data"]["monitor_check_time"] == "06:00:00"
    assert defaults["data"]["deals_min_discount_pct"] == 50
    assert defaults["data"]["deals_monthly_run_cap"] == 60
    assert defaults["data"]["history_retention_months"] == 12
    assert defaults["data"]["deals_notify_service"] == ""
    assert defaults["data"]["deals_renotify"] is False

    form = await hass.config_entries.options.async_init(entry.entry_id)
    bad = await hass.config_entries.options.async_configure(
        form["flow_id"], {**base, "monitor": {"deals_notify_service": "notify"}}
    )
    assert bad["errors"] == {"monitor": "invalid_notify_service"}

    saved = await hass.config_entries.options.async_configure(
        form["flow_id"],
        {
            **base,
            "monitor": {
                "monitor_check_time": "07:30:00",
                "monitor_check_days": 2,
                "deals_min_discount_pct": 30,
                "deals_monthly_run_cap": 10,
                "history_retention_months": 6,
                "deals_notify_service": "notify.mobile_app_owner",
                "deals_renotify": True,
            },
        },
    )
    assert saved["data"]["monitor_check_time"] == "07:30:00"
    assert saved["data"]["monitor_check_days"] == 2
    assert saved["data"]["deals_notify_service"] == "notify.mobile_app_owner"
    assert saved["data"]["deals_renotify"] is True
