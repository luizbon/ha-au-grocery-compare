"""Tests for the Amazon AU provider (Apify-backed, grocery-filtered, off by default)."""

from __future__ import annotations

import json
import re

import aiohttp
import pytest
from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    AMAZON_PRIME_NOTE,
    AMAZON_SHIPPING_NOTE,
    CONF_AMAZON_ASSUME_PRIME,
    CONF_AMAZON_EXCLUDE_TERMS,
    CONF_AMAZON_FLAG_SHIPPING,
    CONF_AMAZON_MAX_ITEMS,
    CONF_APIFY_TOKEN,
    CONF_CACHE_TTL_HOURS,
    CONF_ENABLED_STORES,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    SERVICE_REFRESH_PRICES,
)
from custom_components.au_grocery_compare.models import ProductCandidate, RetailerId
from custom_components.au_grocery_compare.providers import AmazonProvider, RetailerThrottler
from custom_components.au_grocery_compare.providers.amazon import (
    is_relevant,
    pack_size_from_title,
    parse_exclude_terms,
)
from tests.conftest import load_fixture_json

APIFY_RE = re.compile(
    r"https://api\.apify\.com/v2/acts/gio21~amazon-search/run-sync-get-dataset-items.*"
)
TOKEN = "apify_amazon_secret_token"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Devondale Full Cream Milk 1 Litre (Pack of 3)", "3 x 1L"),
        ("Pauls Zymil UHT Full Cream Milk 1 Litre (Pack of 12)", "12 x 1L"),
        ("Au Kingcare Pure Full Cream Milk 200ml*24 boxes/carton", "24 x 200ml"),
        ("Daawat Basmati Rice, 5 kg", "5kg"),
        ("Huggies Infant Nappies Size 2 192 Count - One Month Supply", "192pk"),
        ("Mystery gift", ""),
    ],
)
def test_pack_size_from_title(title: str, expected: str) -> None:
    """Pack sizes (and multipacks) are read from titles so unit prices can be computed."""
    assert pack_size_from_title(title) == expected


def test_relevance_and_exclude_term_parsing() -> None:
    """Results must share at least half of the search words; terms split on commas/newlines."""
    assert is_relevant("Devondale Full Cream Milk 1 Litre", "full cream milk 2l")
    assert not is_relevant("Phone case for iPhone", "full cream milk 2l")
    assert is_relevant("anything", "")
    assert parse_exclude_terms("Case, toy\n Book ,") == ("case", "toy", "book")
    assert parse_exclude_terms(None) == ()


async def _search(**kwargs: object) -> tuple[object, dict]:
    dataset = load_fixture_json("apify_amazon_au_search.json")
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(APIFY_RE, payload=dataset)
            provider = AmazonProvider(
                session, "gio21/amazon-search", TOKEN, throttler=RetailerThrottler(0.0), **kwargs
            )
            result = await provider.search_terms(
                ["full cream milk 2l", "basmati rice 5kg", "huggies nappies"], "2000", 5
            )
            call = next(iter(mocked.requests.values()))[0]
            return result, call.kwargs


async def test_amazon_batches_terms_into_one_run_with_configured_input() -> None:
    """One billed run carries every term, the domain and a cost cap; the token is a header."""
    result, kwargs = await _search(max_items_per_term=4, domain="amazon.com.au")
    assert kwargs["json"] == {
        "keywords": ["full cream milk 2l", "basmati rice 5kg", "huggies nappies"],
        "domain": "amazon.com.au",
        "maxItems": 12,
    }
    assert kwargs["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in json.dumps(kwargs["params"])
    assert result.status == "ok"
    assert result.pricing_scope == "national"
    assert result.source == "apify"


async def test_amazon_candidates_have_unit_prices_flags_and_ignore_fake_was_price() -> None:
    """Pack sizes give $/L and $/kg; shipping is flagged; the actor's listPrice is not a special."""
    result, _ = await _search()
    by_id = {c.product_id: c for c in result.candidates}
    three_pack = by_id["B0G92SQHN7"]
    assert three_pack.retailer is RetailerId.AMAZON
    assert three_pack.pack_size_text == "3 x 1L"
    assert three_pack.unit_price_aud == pytest.approx(2.2)
    assert three_pack.unit_measure == "L"
    assert three_pack.was_price_aud is None
    assert three_pack.on_special is False
    assert three_pack.shipping_note == AMAZON_SHIPPING_NOTE
    assert three_pack.image_url and three_pack.product_url
    rice = next(c for c in result.candidates if "Daawat" in c.name)
    assert rice.unit_price_aud == pytest.approx(23.51 / 5)
    assert rice.unit_measure == "kg"


async def test_amazon_filters_noise_sponsored_and_dedupes_and_flag_can_be_off() -> None:
    """Excluded words, sponsored rows, unrelated rows and duplicates are dropped by settings."""
    rows = [
        {"keyword": "milk", "asin": "A1", "title": "Full Cream Milk 1L", "price": 2.0},
        {"keyword": "milk", "asin": "A1", "title": "Full Cream Milk 1L", "price": 2.0},
        {"keyword": "milk", "asin": "A2", "title": "Milk frother toy", "price": 9.0},
        {"keyword": "milk", "asin": "A3", "title": "Milk Powder", "price": 5.0, "sponsored": True},
        {"keyword": "milk", "asin": "A4", "title": "Garden hose", "price": 20.0},
        {"keyword": "milk", "asin": "A5", "title": "Milk Free", "price": 0},
        {"keyword": "milk", "asin": "A6", "title": "Oat Milk 1L", "price": "$3.50"},
    ]
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(APIFY_RE, payload=rows)
            provider = AmazonProvider(
                session,
                "gio21~amazon-search",
                TOKEN,
                exclude_terms="toy",
                flag_shipping=False,
                throttler=RetailerThrottler(0.0),
            )
            result = await provider.search("milk", "2000", 5)
    assert [c.product_id for c in result.candidates] == ["A1", "A6"]
    assert {c.shipping_note for c in result.candidates} == {""}


async def test_amazon_assume_prime_drops_delivery_flag_and_adds_prime_note() -> None:
    """With Prime assumed, no '+ delivery' note remains and a Prime note is set instead."""
    rows = [{"keyword": "milk", "asin": "A1", "title": "Full Cream Milk 1L", "price": 2.0}]
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(APIFY_RE, payload=rows)
            provider = AmazonProvider(
                session,
                "gio21~amazon-search",
                TOKEN,
                assume_prime=True,
                throttler=RetailerThrottler(0.0),
            )
            result = await provider.search("milk", "2000", 5)
    (cand,) = result.candidates
    assert cand.shipping_note == ""
    assert cand.prime_note == AMAZON_PRIME_NOTE
    assert cand.price_aud == 2.0
    assert ProductCandidate.from_dict(cand.to_dict()).prime_note == AMAZON_PRIME_NOTE


async def test_amazon_prime_is_off_by_default() -> None:
    """Default provider keeps the delivery flag and no Prime note."""
    rows = [{"keyword": "milk", "asin": "A1", "title": "Full Cream Milk 1L", "price": 2.0}]
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(APIFY_RE, payload=rows)
            provider = AmazonProvider(
                session, "gio21~amazon-search", TOKEN, throttler=RetailerThrottler(0.0)
            )
            result = await provider.search("milk", "2000", 5)
    assert result.candidates[0].shipping_note == AMAZON_SHIPPING_NOTE
    assert result.candidates[0].prime_note == ""


async def test_amazon_without_token_reports_auth_error_without_a_request() -> None:
    """A missing token is a clear status, never a request."""
    async with aiohttp.ClientSession() as session:
        provider = AmazonProvider(session, "gio21~amazon-search", "")
        result = await provider.search("milk", "2000", 5)
    assert result.status == "auth_error"


def _entry(stores: list[str], **options: object) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: stores,
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_CACHE_TTL_HOURS: 12,
            CONF_APIFY_TOKEN: TOKEN,
            **options,
        },
    )


async def test_amazon_lookup_is_one_apify_run_and_fills_totals_and_health(
    hass: HomeAssistant,
) -> None:
    """Enabling Amazon bills one batched run per lookup and surfaces total, health, flag."""
    dataset = load_fixture_json("apify_amazon_au_search.json")
    entry = _entry(["amazon"], **{CONF_AMAZON_MAX_ITEMS: 5})
    entry.add_to_hass(hass)

    with aioresponses() as mocked:
        mocked.post(APIFY_RE, payload=dataset)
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

        posts = [c for calls in mocked.requests.values() for c in calls]
        assert posts
        assert all(call.kwargs["json"]["maxItems"] == 5 for call in posts)
        assert hass.states.get("sensor.au_grocery_amazon_au_total") is not None
        assert float(hass.states.get("sensor.au_grocery_amazon_au_total").state) > 0
        health = hass.states.get("sensor.au_grocery_provider_status").attributes["stores"]
        assert health["amazon"]["source"] == "apify"
        assert health["amazon"]["status"] == "ok"

        coordinator = hass.data[DOMAIN][entry.entry_id]
        payload = json.dumps(coordinator.get_frontend_payload())
        assert TOKEN not in payload
        assert AMAZON_SHIPPING_NOTE in payload


async def test_amazon_is_off_by_default_and_never_used_for_typeahead(hass: HomeAssistant) -> None:
    """Default stores exclude Amazon (no Apify call); typeahead never queries it even if on."""
    default_entry = _entry(["woolworths", "coles", "aldi"])
    default_entry.add_to_hass(hass)
    with aioresponses() as mocked:
        assert await hass.config_entries.async_setup(default_entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][default_entry.entry_id]
        assert RetailerId.AMAZON not in coordinator.enabled_stores
        assert not mocked.requests

    coordinator.entry = _entry(
        ["amazon", "aldi"], **{CONF_AMAZON_EXCLUDE_TERMS: "", CONF_AMAZON_FLAG_SHIPPING: False}
    )
    assert RetailerId.AMAZON in coordinator.enabled_stores
    assert coordinator.build_direct_provider(RetailerId.AMAZON).supports_native_search is False
    assert coordinator.build_direct_provider(RetailerId.AMAZON)._assume_prime is False

    coordinator.entry = _entry(["amazon", "aldi"], **{CONF_AMAZON_ASSUME_PRIME: True})
    assert coordinator.build_direct_provider(RetailerId.AMAZON)._assume_prime is True
