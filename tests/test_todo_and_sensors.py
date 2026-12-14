"""Integration tests for coordinator, todo entity, sensors, cache fallback, and services."""

from __future__ import annotations

import re

import pytest
from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    CONF_CACHE_TTL_HOURS,
    CONF_ENABLED_STORES,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    SERVICE_CLEAR_BOUGHT,
    SERVICE_PIN_PRODUCT,
    SERVICE_REFRESH_PRICES,
)
from tests.conftest import load_fixture_json, load_fixture_text


def _make_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_CACHE_TTL_HOURS: 12,
        },
    )


async def test_todo_sync_and_sensor_updates_with_live_and_fallback_cache(
    hass: HomeAssistant,
) -> None:
    """Adding/completing todo items updates split/store/savings/provider sensors and falls back to cache."""
    wow_payload = load_fixture_json("woolworths_milk.json")
    coles_html = load_fixture_text("coles_search.html")
    aldi_payload = load_fixture_json("aldi_milk.json")

    entry = _make_entry()
    entry.add_to_hass(hass)

    with aioresponses() as mocked:
        mocked.get(
            re.compile(r"https://www\.woolworths\.com\.au/apis/ui/Search/products.*"),
            payload=wow_payload,
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://www\.coles\.com\.au/search/products.*"),
            status=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            body=coles_html,
        )
        mocked.get(
            re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
            payload=aldi_payload,
            repeat=True,
        )

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert hass.states.get("todo.au_grocery_list") is not None
        assert hass.states.get("sensor.au_grocery_split_total") is not None
        assert hass.states.get("sensor.au_grocery_woolworths_total") is not None
        assert hass.states.get("sensor.au_grocery_coles_total") is not None
        assert hass.states.get("sensor.au_grocery_aldi_total") is not None
        assert hass.states.get("sensor.au_grocery_potential_savings") is not None
        assert hass.states.get("sensor.au_grocery_provider_status") is not None

        await hass.services.async_call(
            "todo",
            "add_item",
            {"entity_id": "todo.au_grocery_list", "item": "Full Cream Milk 2L"},
            blocking=True,
        )
        await hass.services.async_call(
            DOMAIN,
            SERVICE_REFRESH_PRICES,
            {"force": True},
            blocking=True,
        )
        await hass.async_block_till_done()

        # Woolworths is cheapest ($3.10 vs ALDI $3.39 vs Coles $3.40)
        assert float(hass.states.get("sensor.au_grocery_split_total").state) == pytest.approx(3.10)
        assert float(hass.states.get("sensor.au_grocery_woolworths_total").state) == pytest.approx(
            3.10
        )
        assert float(hass.states.get("sensor.au_grocery_coles_total").state) == pytest.approx(3.40)
        assert float(hass.states.get("sensor.au_grocery_aldi_total").state) == pytest.approx(3.39)
        assert float(hass.states.get("sensor.au_grocery_potential_savings").state) == pytest.approx(
            0.00
        )

        provider_state = hass.states.get("sensor.au_grocery_provider_status")
        assert provider_state.state == "ok"
        assert "candidates" not in provider_state.attributes
        assert provider_state.attributes["stores"]["woolworths"]["status"] == "ok"
        assert provider_state.attributes["stores"]["woolworths"]["pricing_scope"] == "postcode"
        assert provider_state.attributes["stores"]["aldi"]["pricing_scope"] == "national"
        assert provider_state.attributes["stores"]["coles"]["pricing_scope"] == "national"

        # Now Coles returns 403 on forced refresh — should degrade cleanly and fall back to cache!
        mocked.get(
            re.compile(r"https://www\.coles\.com\.au/search/products.*"),
            status=403,
            body="Forbidden",
        )
        await hass.services.async_call(
            DOMAIN,
            SERVICE_REFRESH_PRICES,
            {"force": True},
            blocking=True,
        )
        await hass.async_block_till_done()

        assert float(hass.states.get("sensor.au_grocery_coles_total").state) == pytest.approx(3.40)
        degraded_state = hass.states.get("sensor.au_grocery_provider_status")
        assert degraded_state.state in {"degraded", "cached"}
        assert degraded_state.attributes["stores"]["coles"]["status"] in {"blocked", "cached"}

        # Pin a more expensive Woolworths product via service
        await hass.services.async_call(
            DOMAIN,
            SERVICE_PIN_PRODUCT,
            {
                "query": "Full Cream Milk 2L",
                "retailer": "woolworths",
                "product_id": "107379",
            },
            blocking=True,
        )
        await hass.async_block_till_done()
        assert float(hass.states.get("sensor.au_grocery_woolworths_total").state) == pytest.approx(
            4.20
        )

        # Mark bought via todo.update_item
        await hass.services.async_call(
            "todo",
            "update_item",
            {
                "entity_id": "todo.au_grocery_list",
                "item": "Full Cream Milk 2L",
                "status": "completed",
            },
            blocking=True,
        )
        await hass.async_block_till_done()
        assert float(hass.states.get("sensor.au_grocery_split_total").state) == pytest.approx(0.0)

        # Clear bought via service
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CLEAR_BOUGHT,
            {},
            blocking=True,
        )
        await hass.async_block_till_done()
        assert int(hass.states.get("todo.au_grocery_list").state) == 0


async def test_zero_match_sensors_report_unknown_not_zero(hass: HomeAssistant) -> None:
    """When active items exist but 0 are matched, total/savings sensors report unknown instead of 0.0."""
    entry = _make_entry()
    entry.add_to_hass(hass)

    with aioresponses() as mocked:
        mocked.get(
            re.compile(r"https://www\.woolworths\.com\.au/apis/ui/Search/products.*"),
            status=403,
            body="Forbidden",
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://www\.coles\.com\.au/search/products.*"),
            status=403,
            body="Forbidden",
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
            payload={"data": []},
            repeat=True,
        )

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "todo",
            "add_item",
            {"entity_id": "todo.au_grocery_list", "item": "Unmatched Specialty Item"},
            blocking=True,
        )
        await hass.services.async_call(
            DOMAIN,
            SERVICE_REFRESH_PRICES,
            {"force": True},
            blocking=True,
        )
        await hass.async_block_till_done()

        assert hass.states.get("sensor.au_grocery_split_total").state == "unknown"
        assert hass.states.get("sensor.au_grocery_woolworths_total").state == "unknown"
        assert hass.states.get("sensor.au_grocery_coles_total").state == "unknown"
        assert hass.states.get("sensor.au_grocery_aldi_total").state == "unknown"
        assert hass.states.get("sensor.au_grocery_potential_savings").state == "unknown"


async def test_byo_fallback_diagnostics_redaction_and_unload(hass: HomeAssistant) -> None:
    """When Coles direct is blocked, BYO fallback serves Coles prices; diagnostics redacts token; unload cleans up."""
    from custom_components.au_grocery_compare.const import (
        BYO_MODE_FALLBACK,
        CONF_BYO_COLES_MODE,
        CONF_BYO_ENABLED,
        CONF_BYO_TOKEN,
        CONF_BYO_URL,
    )
    from custom_components.au_grocery_compare.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    byo_payload = load_fixture_json("byo_rest_response.json")
    wow_payload = load_fixture_json("woolworths_milk.json")
    aldi_payload = load_fixture_json("aldi_milk.json")
    secret_token = "top-secret-token-xyz"

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_BYO_ENABLED: True,
            CONF_BYO_URL: "https://example.test/prices",
            CONF_BYO_TOKEN: secret_token,
            CONF_BYO_COLES_MODE: BYO_MODE_FALLBACK,
        },
    )
    entry.add_to_hass(hass)

    with aioresponses() as mocked:
        mocked.get(
            re.compile(r"https://www\.woolworths\.com\.au/apis/ui/Search/products.*"),
            payload=wow_payload,
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://www\.coles\.com\.au/search/products.*"),
            status=403,
            body="Forbidden",
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
            payload=aldi_payload,
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://example\.test/prices.*"),
            payload=byo_payload,
            repeat=True,
        )

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "todo",
            "add_item",
            {"entity_id": "todo.au_grocery_list", "item": "Full Cream Milk 2L"},
            blocking=True,
        )
        await hass.services.async_call(
            DOMAIN, SERVICE_REFRESH_PRICES, {"force": True}, blocking=True
        )
        await hass.async_block_till_done()

        # BYO Coles returned $3.05 (beating Woolworths $3.10 and ALDI $3.39)
        assert float(hass.states.get("sensor.au_grocery_coles_total").state) == pytest.approx(3.05)
        assert float(hass.states.get("sensor.au_grocery_split_total").state) == pytest.approx(3.05)
        provider_state = hass.states.get("sensor.au_grocery_provider_status")
        assert provider_state.attributes["stores"]["coles"]["source"] == "byo"
        assert provider_state.attributes["stores"]["coles"]["pricing_scope"] == "postcode"

        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["entry_options"][CONF_BYO_TOKEN] == "**REDACTED**"
        assert diag["entry_options"][CONF_BYO_URL] == "**REDACTED**"
        assert secret_token not in str(diag)
        assert "example.test" not in str(diag["entry_options"])

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert not hass.services.has_service(DOMAIN, SERVICE_REFRESH_PRICES)
