"""Tests for Woolworths, Coles, ALDI, and BYO REST price providers."""

from __future__ import annotations

import asyncio
import re
import time

import aiohttp
import pytest
from aioresponses import aioresponses

from custom_components.au_grocery_compare.models import RetailerId
from custom_components.au_grocery_compare.providers import (
    AldiProvider,
    ByoRestProvider,
    ColesProvider,
    RetailerThrottler,
    WoolworthsProvider,
)
from tests.conftest import load_fixture_json, load_fixture_text


async def test_woolworths_provider_parses_fixture_and_sends_postcode() -> None:
    """Woolworths adapter parses public product search JSON into ProductCandidates."""
    payload = load_fixture_json("woolworths_milk.json")
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                re.compile(r"https://www\.woolworths\.com\.au/apis/ui/Search/products.*"),
                payload=payload,
            )
            provider = WoolworthsProvider(session, throttler=RetailerThrottler(0.0))
            result = await provider.search("full cream milk 2L", postcode="2000", limit=5)

            first_call = next(iter(mocked.requests.values()))[0]
            assert first_call.kwargs["params"]["postcode"] == "2000"

    assert result.status == "ok"
    assert result.retailer == RetailerId.WOOLWORTHS
    assert result.pricing_scope == "postcode"
    assert len(result.candidates) == 2
    first, second = result.candidates
    assert first.product_id == "888140"
    assert first.price_aud == pytest.approx(3.10)
    assert first.unit_price_aud == pytest.approx(1.55)
    assert first.unit_measure == "L"
    assert second.on_special is True
    assert second.was_price_aud == pytest.approx(4.80)


async def test_woolworths_provider_classifies_akamai_403_with_byo_hint() -> None:
    """Woolworths Akamai 403 classifies cleanly as blocked with actionable BYO hint."""
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                re.compile(r"https://www\.woolworths\.com\.au/apis/ui/Search/products.*"),
                status=403,
                headers={"Content-Type": "text/html"},
                body="<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD><BODY>errors.edgesuite.net</BODY></HTML>",
            )
            provider = WoolworthsProvider(session, throttler=RetailerThrottler(0.0))
            result = await provider.search("full cream milk 2L", postcode="2000", limit=5)

    assert result.status == "blocked"
    assert result.candidates == []
    assert result.error is not None
    assert "Apify" in result.error and "Custom REST" in result.error


async def test_coles_provider_parses_next_data_ssr_html() -> None:
    """Coles adapter parses __NEXT_DATA__ from public /search/products SSR HTML."""
    html_payload = load_fixture_text("coles_search.html")
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                re.compile(r"https://www\.coles\.com\.au/search/products.*"),
                status=200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                body=html_payload,
            )
            provider = ColesProvider(session, throttler=RetailerThrottler(0.0))
            result = await provider.search("full cream milk 2L", postcode="2000", limit=5)

    assert result.status == "ok"
    assert result.retailer == RetailerId.COLES
    assert result.pricing_scope == "national"
    assert len(result.candidates) == 2
    assert result.candidates[0].product_id == "439693"
    assert result.candidates[0].price_aud == pytest.approx(3.40)
    assert result.candidates[0].unit_price_aud == pytest.approx(1.70)
    assert result.candidates[0].unit_measure == "L"
    assert result.candidates[1].on_special is True
    assert result.candidates[1].was_price_aud == pytest.approx(4.60)


async def test_aldi_provider_uses_valid_page_limit_and_discontinued_stock_flag() -> None:
    """ALDI AU v3 adapter snaps limit to allowed [12,16,24,30,32,48,60] and uses discontinued flag."""
    payload = load_fixture_json("aldi_milk.json")
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
                payload=payload,
            )
            provider = AldiProvider(session, throttler=RetailerThrottler(0.0))
            result = await provider.search("full cream milk 2L", postcode="2000", limit=5)

            first_call = next(iter(mocked.requests.values()))[0]
            sent_limit = int(first_call.kwargs["params"]["limit"])
            assert sent_limit in {12, 16, 24, 30, 32, 48, 60}

    assert result.status == "ok"
    assert result.retailer == RetailerId.ALDI
    assert result.pricing_scope == "national"
    assert len(result.candidates) == 2

    milk, eggs = result.candidates
    assert milk.product_id == "000000000000398689"
    assert milk.name == "Farmdale Full Cream Milk 2L"
    assert milk.price_aud == pytest.approx(3.39)
    assert milk.unit_price_aud == pytest.approx(1.70)
    assert milk.unit_measure == "L"
    # Live ALDI walk-in items have notForSale=true & discontinued=false -> must be in_stock=True
    assert milk.in_stock is True
    # Discontinued ALDI item -> in_stock=False
    assert eggs.in_stock is False
    assert eggs.unit_price_aud == pytest.approx(10.0)
    assert eggs.unit_measure == "kg"


async def test_coles_provider_classifies_403_429_html_challenge_and_timeout_without_bypass() -> (
    None
):
    """HTTP 403/429, bot-challenge HTML without __NEXT_DATA__, and timeouts report clean statuses."""
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            url_re = re.compile(r"https://www\.coles\.com\.au/search/products.*")
            mocked.get(url_re, status=403, body="Forbidden")
            mocked.get(url_re, status=429, body="Too Many Requests")
            mocked.get(
                url_re,
                status=200,
                headers={"Content-Type": "text/html"},
                body="<html><body>Please verify you are human - Incapsula incident</body></html>",
            )
            mocked.get(url_re, exception=TimeoutError())

            provider = ColesProvider(session, throttler=RetailerThrottler(0.0))
            r_403 = await provider.search("milk", postcode="2000", limit=5)
            r_429 = await provider.search("milk", postcode="2000", limit=5)
            r_html = await provider.search("milk", postcode="2000", limit=5)
            r_timeout = await provider.search("milk", postcode="2000", limit=5)

    assert r_403.status == "blocked"
    assert r_403.error is not None and "Apify" in r_403.error and "Custom REST" in r_403.error
    assert r_403.candidates == []
    assert r_429.status == "rate_limited"
    assert r_html.status == "blocked"
    assert r_html.error is not None and "Apify" in r_html.error and "Custom REST" in r_html.error
    assert r_timeout.status == "error"


async def test_byo_rest_provider_supports_dict_and_flat_list_with_bearer_auth() -> None:
    """BYO REST/Apify provider parses keyed dict and flat dataset list payloads with postcode."""
    dict_payload = load_fixture_json("byo_rest_response.json")
    flat_payload = [
        {
            "retailer": "aldi",
            "product_id": "apify-a1",
            "name": "ALDI Farmdale Full Cream Milk 2L",
            "brand": "Farmdale",
            "pack_size_text": "2L",
            "price_aud": 3.09,
            "in_stock": True,
        }
    ]
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.get(
                re.compile(r"https://example\.test/grocery-prices.*"),
                payload=dict_payload,
            )
            mocked.get(
                re.compile(r"https://example\.test/apify-dataset.*"),
                payload=flat_payload,
            )
            byo_dict = ByoRestProvider(
                session=session,
                retailer=RetailerId.COLES,
                endpoint_url="https://example.test/grocery-prices",
                token="secret-test-token",
                throttler=RetailerThrottler(0.0),
            )
            res_dict = await byo_dict.search("full cream milk 2L", postcode="2000", limit=5)

            byo_flat = ByoRestProvider(
                session=session,
                retailer=RetailerId.ALDI,
                endpoint_url="https://example.test/apify-dataset",
                token=None,
                throttler=RetailerThrottler(0.0),
            )
            res_flat = await byo_flat.search("full cream milk 2L", postcode="2000", limit=5)

            first_call = next(iter(mocked.requests.values()))[0]
            assert first_call.kwargs["headers"]["Authorization"] == "Bearer secret-test-token"
            assert first_call.kwargs["params"]["postcode"] == "2000"

    assert res_dict.status == "ok"
    assert res_dict.source == "byo"
    assert res_dict.pricing_scope == "postcode"
    assert len(res_dict.candidates) == 1
    assert res_dict.candidates[0].product_id == "byo-c-1"
    assert res_dict.candidates[0].source == "byo"

    assert res_flat.status == "ok"
    assert len(res_flat.candidates) == 1
    assert res_flat.candidates[0].product_id == "apify-a1"
    assert res_flat.candidates[0].unit_price_aud == pytest.approx(1.545)


async def test_retailer_throttler_spaces_requests() -> None:
    """Per-retailer throttler enforces minimum interval between sequential requests."""
    throttler = RetailerThrottler(0.05)
    t0 = time.monotonic()
    await throttler.wait()
    await throttler.wait()
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.045
    await asyncio.sleep(0)
