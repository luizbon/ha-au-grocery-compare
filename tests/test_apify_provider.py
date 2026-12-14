"""Tests for native Apify provider, per-store routing, error redaction, and cache fallback."""

from __future__ import annotations

import json
import re

import aiohttp
import pytest
from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    BYO_MODE_FALLBACK,
    CONF_APIFY_ACTOR_ID,
    CONF_APIFY_TOKEN,
    CONF_BYO_COLES_MODE,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_CACHE_TTL_HOURS,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_EXTERNAL_TIMEOUT_SECONDS,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    ROUTING_ALL_ENABLED,
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_WOOLWORTHS_ONLY,
    SERVICE_REFRESH_PRICES,
)
from custom_components.au_grocery_compare.models import RetailerId
from custom_components.au_grocery_compare.providers import (
    ApifyProvider,
    RetailerThrottler,
    normalize_apify_actor_id,
)
from tests.conftest import load_fixture_json, load_fixture_text


def test_normalize_apify_actor_id() -> None:
    """Actor slugs accept owner~name or owner/name and reject path-traversal/unsafe input."""
    assert (
        normalize_apify_actor_id("serenido/au-supermarket-prices")
        == "serenido~au-supermarket-prices"
    )
    assert (
        normalize_apify_actor_id("serenido~au-supermarket-prices")
        == "serenido~au-supermarket-prices"
    )
    assert normalize_apify_actor_id("../etc/passwd") is None
    assert normalize_apify_actor_id("https://evil.test/foo") is None
    assert normalize_apify_actor_id("") is None


async def test_apify_provider_bearer_auth_and_dataset_parsing() -> None:
    """Apify provider POSTs to run-sync-get-dataset-items with Bearer header (never query token)."""
    dataset = load_fixture_json("apify_woolworths_milk.json")
    token = "apify_test_token_12345"

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(
                re.compile(
                    r"https://api\.apify\.com/v2/acts/serenido~au-supermarket-prices/run-sync-get-dataset-items.*"
                ),
                payload=dataset,
            )
            provider = ApifyProvider(
                session=session,
                retailer=RetailerId.WOOLWORTHS,
                actor_id="serenido/au-supermarket-prices",
                token=token,
                throttler=RetailerThrottler(0.0),
                timeout_seconds=35.0,
            )
            result = await provider.search("full cream milk 2L", postcode="2000", limit=5)

            req_key, calls = next(iter(mocked.requests.items()))
            call = calls[0]
            assert call.kwargs["headers"]["Authorization"] == f"Bearer {token}"
            # Token must NEVER appear in URL or query params
            assert token not in str(req_key[1])
            assert token not in str(call.kwargs.get("params", {}))
            assert call.kwargs["json"]["postcode"] == "2000"
            assert call.kwargs["json"]["stores"] == ["woolworths"]

    assert result.status == "ok"
    assert result.source == "apify"
    assert result.pricing_scope == "postcode"
    # Filtered to Woolworths only (Coles row in dataset ignored)
    assert len(result.candidates) == 2
    first, second = result.candidates
    assert first.product_id == "888140"
    assert first.price_aud == pytest.approx(3.10)
    assert first.unit_price_aud == pytest.approx(1.55)
    assert first.unit_measure == "L"
    assert first.source == "apify"
    assert second.on_special is True
    assert second.was_price_aud == pytest.approx(4.80)


async def test_apify_provider_classifies_401_402_429_and_timeout_with_redacted_token() -> None:
    """HTTP 401/403, 402 credit limit, 429 rate limit, and timeout classify cleanly without token leaks."""
    token = "apify_super_secret_token_999"
    url_re = re.compile(
        r"https://api\.apify\.com/v2/acts/serenido~au-supermarket-prices/run-sync-get-dataset-items.*"
    )

    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(url_re, status=401, body=f"Invalid token {token}")
            mocked.post(url_re, status=402, body="Monthly usage hard limit exceeded")
            mocked.post(url_re, status=429, body="Too Many Requests")
            mocked.post(url_re, exception=TimeoutError())

            provider = ApifyProvider(
                session=session,
                retailer=RetailerId.WOOLWORTHS,
                actor_id="serenido~au-supermarket-prices",
                token=token,
                throttler=RetailerThrottler(0.0),
                timeout_seconds=35.0,
            )
            r_401 = await provider.search("milk", postcode="2000", limit=5)
            r_402 = await provider.search("milk", postcode="2000", limit=5)
            r_429 = await provider.search("milk", postcode="2000", limit=5)
            r_timeout = await provider.search("milk", postcode="2000", limit=5)

    assert r_401.status == "auth_error"
    assert r_402.status == "quota_exceeded"
    assert r_402.error is not None and "credit" in r_402.error.lower()
    assert r_429.status == "rate_limited"
    assert r_timeout.status == "error"
    for res in (r_401, r_402, r_429, r_timeout):
        assert token not in (res.error or "")


async def test_routing_woolworths_only_keeps_aldi_and_coles_direct_and_caches_apify(
    hass: HomeAssistant,
) -> None:
    """woolworths_only uses Apify only for Woolworths, keeps ALDI/Coles direct, and caches Apify hits."""
    apify_dataset = load_fixture_json("apify_woolworths_milk.json")
    coles_html = load_fixture_text("coles_search.html")
    aldi_payload = load_fixture_json("aldi_milk.json")
    token = "apify_test_token_secret"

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
            CONF_CACHE_TTL_HOURS: 12,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
            CONF_APIFY_TOKEN: token,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_EXTERNAL_TIMEOUT_SECONDS: 35,
        },
    )
    entry.add_to_hass(hass)

    apify_re = re.compile(
        r"https://api\.apify\.com/v2/acts/serenido~au-supermarket-prices/run-sync-get-dataset-items.*"
    )

    with aioresponses() as mocked:
        mocked.post(apify_re, payload=apify_dataset)
        mocked.get(
            re.compile(r"https://www\.coles\.com\.au/search/products.*"),
            status=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            body=coles_html,
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
            payload=aldi_payload,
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

        assert float(hass.states.get("sensor.au_grocery_woolworths_total").state) == pytest.approx(
            3.10
        )
        assert float(hass.states.get("sensor.au_grocery_coles_total").state) == pytest.approx(3.40)
        assert float(hass.states.get("sensor.au_grocery_aldi_total").state) == pytest.approx(3.39)

        health = hass.states.get("sensor.au_grocery_provider_status").attributes["stores"]
        assert health["woolworths"]["source"] == "apify"
        assert health["woolworths"]["status"] == "ok"
        assert health["coles"]["source"] == "direct"
        assert health["aldi"]["source"] == "direct"

        # Non-forced refresh must use fresh LRU cache (zero second Apify POST call!)
        await hass.services.async_call(
            DOMAIN, SERVICE_REFRESH_PRICES, {"force": False}, blocking=True
        )
        await hass.async_block_till_done()

        # Verify frontend payload never contains token
        coordinator = hass.data[DOMAIN][entry.entry_id]
        assert token not in json.dumps(coordinator.get_frontend_payload())

        # On forced refresh when Apify returns 402 (credits exhausted), fall back cleanly to stale cache!
        mocked.post(apify_re, status=402, body="Monthly usage hard limit exceeded")
        await hass.services.async_call(
            DOMAIN, SERVICE_REFRESH_PRICES, {"force": True}, blocking=True
        )
        await hass.async_block_till_done()

        assert float(hass.states.get("sensor.au_grocery_woolworths_total").state) == pytest.approx(
            3.10
        )
        provider_state = hass.states.get("sensor.au_grocery_provider_status")
        assert provider_state.state == "degraded"
        assert provider_state.attributes["stores"]["woolworths"]["status"] == "quota_exceeded"


async def test_routing_blocked_fallback_and_all_enabled(hass: HomeAssistant) -> None:
    """blocked_fallback uses Apify only when direct blocks; all_enabled routes every store via Apify."""
    apify_dataset = load_fixture_json("apify_woolworths_milk.json")
    aldi_payload = load_fixture_json("aldi_milk.json")
    apify_re = re.compile(
        r"https://api\.apify\.com/v2/acts/serenido~au-supermarket-prices/run-sync-get-dataset-items.*"
    )

    # 1. blocked_fallback: Woolworths + Coles direct 403 -> both fall back to Apify; ALDI stays direct
    entry_fb = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"],
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
            CONF_APIFY_TOKEN: "apify_test_token",
            CONF_EXTERNAL_ROUTING: ROUTING_BLOCKED_FALLBACK,
        },
    )
    entry_fb.add_to_hass(hass)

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
            payload=aldi_payload,
            repeat=True,
        )
        mocked.post(apify_re, payload=apify_dataset, repeat=True)

        assert await hass.config_entries.async_setup(entry_fb.entry_id)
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

        stores = hass.states.get("sensor.au_grocery_provider_status").attributes["stores"]
        assert stores["woolworths"]["source"] == "apify"
        assert stores["coles"]["source"] == "apify"
        assert stores["aldi"]["source"] == "direct"
        assert float(hass.states.get("sensor.au_grocery_woolworths_total").state) == pytest.approx(
            3.10
        )
        assert float(hass.states.get("sensor.au_grocery_coles_total").state) == pytest.approx(3.40)

        assert await hass.config_entries.async_unload(entry_fb.entry_id)

    # 2. all_enabled: every enabled store routes through Apify directly without direct HTTP calls
    entry_all = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery All Apify",
        data={
            CONF_LIST_NAME: "AU Grocery All Apify",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths", "coles"],
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
            CONF_APIFY_TOKEN: "apify_test_token",
            CONF_EXTERNAL_ROUTING: ROUTING_ALL_ENABLED,
        },
    )
    entry_all.add_to_hass(hass)

    with aioresponses() as mocked:
        mocked.post(apify_re, payload=apify_dataset, repeat=True)

        assert await hass.config_entries.async_setup(entry_all.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "todo",
            "add_item",
            {"entity_id": "todo.au_grocery_all_apify", "item": "Full Cream Milk 2L"},
            blocking=True,
        )
        await hass.services.async_call(
            DOMAIN,
            SERVICE_REFRESH_PRICES,
            {"force": True, "entry_id": entry_all.entry_id},
            blocking=True,
        )
        await hass.async_block_till_done()

        coordinator = hass.data[DOMAIN][entry_all.entry_id]
        assert coordinator.provider_health[RetailerId.WOOLWORTHS].source == "apify"
        assert coordinator.provider_health[RetailerId.COLES].source == "apify"
        assert coordinator.summary.store_totals_aud[RetailerId.WOOLWORTHS] == pytest.approx(3.10)
        assert coordinator.summary.store_totals_aud[RetailerId.COLES] == pytest.approx(3.40)


async def test_legacy_byo_enabled_config_migrates_seamlessly(hass: HomeAssistant) -> None:
    """Existing v0.1.0/v0.1.1 entries with byo_enabled=True keep working with zero migration break."""
    byo_payload = load_fixture_json("byo_rest_response.json")
    aldi_payload = load_fixture_json("aldi_milk.json")

    legacy_entry = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["coles", "aldi"],
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_BYO_ENABLED: True,
            CONF_BYO_URL: "https://example.test/legacy-prices",
            CONF_BYO_TOKEN: "legacy-token",
            CONF_BYO_COLES_MODE: BYO_MODE_FALLBACK,
        },
    )
    legacy_entry.add_to_hass(hass)

    with aioresponses() as mocked:
        mocked.get(
            re.compile(r"https://www\.coles\.com\.au/search/products.*"),
            status=403,
            body="Forbidden",
        )
        mocked.get(
            re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
            payload=aldi_payload,
        )
        mocked.get(
            re.compile(r"https://example\.test/legacy-prices.*"),
            payload=byo_payload,
        )

        assert await hass.config_entries.async_setup(legacy_entry.entry_id)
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

        assert float(hass.states.get("sensor.au_grocery_coles_total").state) == pytest.approx(3.05)
        stores = hass.states.get("sensor.au_grocery_provider_status").attributes["stores"]
        assert stores["coles"]["source"] == "byo"
        assert stores["aldi"]["source"] == "direct"
