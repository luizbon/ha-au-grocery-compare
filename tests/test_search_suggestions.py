"""Lookup-as-you-type: native direct stores only, cached, polite and tolerant of failures."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from typing import Any

from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    CONF_APIFY_ACTOR_ID,
    CONF_BYO_TOKEN,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_POSTCODE,
    CONF_STORE_DISCOUNTS,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    ROUTING_ALL_ENABLED,
    ROUTING_WOOLWORTHS_ONLY,
    WS_ADD_ITEM,
    WS_SEARCH_SUGGESTIONS,
    WS_SELECT_CANDIDATE,
    WS_SUBSCRIBE,
)
from custom_components.au_grocery_compare.models import ProductCandidate, RetailerId
from custom_components.au_grocery_compare.providers import (
    AldiProvider,
    ColesProvider,
    ProviderResult,
    WoolworthsProvider,
)
from tests.conftest import load_fixture_json, load_fixture_text

ALDI_URL = re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*")
COLES_URL = re.compile(r"https://www\.coles\.com\.au/search/products.*")
HTML = {"Content-Type": "text/html; charset=utf-8"}
ALL_STORES = ["woolworths", "coles", "aldi"]


async def _setup(
    hass: HomeAssistant,
    stores: list[str] | None = None,
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_POSTCODE: "2000", CONF_ENABLED_STORES: stores or ALL_STORES},
        options={CONF_THROTTLE_SECONDS: 0.0, **(options or {})},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _mock_native(mocked: aioresponses) -> None:
    mocked.get(ALDI_URL, payload=load_fixture_json("aldi_milk.json"), repeat=True)
    mocked.get(COLES_URL, body=load_fixture_text("coles_search.html"), headers=HTML, repeat=True)


async def _call(client, message: dict[str, Any]) -> dict[str, Any]:
    await client.send_json_auto_id(message)
    response = await client.receive_json()
    while response["type"] == "event":
        response = await client.receive_json()
    return response


def _hosts(mocked: aioresponses) -> list[str]:
    return sorted(url.host for (_, url), calls in mocked.requests.items() for _ in calls)


def test_only_coles_and_aldi_declare_native_search() -> None:
    """Woolworths direct is Akamai-blocked, so it never joins typeahead."""
    assert AldiProvider.supports_native_search
    assert ColesProvider.supports_native_search
    assert not WoolworthsProvider.supports_native_search


async def test_suggestions_never_call_woolworths_or_external_providers(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Even with Apify routing every store, keystrokes only reach ALDI and Coles."""
    await _setup(
        hass,
        options={
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_ALL_ENABLED,
            CONF_APIFY_ACTOR_ID: "owner~actor",
            CONF_BYO_TOKEN: "example-token",
            CONF_STORE_DISCOUNTS: {"aldi": {"always_on_discount_pct": 10}},
        },
    )
    client = await hass_ws_client(hass)
    with aioresponses(passthrough=["http://127.0.0.1"]) as mocked:
        _mock_native(mocked)
        response = await _call(
            client, {"type": WS_SEARCH_SUGGESTIONS, "query": " mil ", "limit": 20}
        )
        assert _hosts(mocked) == ["api.aldi.com.au", "www.coles.com.au"]

    assert response["success"], response
    result = response["result"]
    assert result["query"] == "mil"
    assert result["unavailable"] == []
    suggestions = result["suggestions"]
    assert {s["retailer"] for s in suggestions} == {"aldi", "coles"}
    assert set(suggestions[0]) == {
        "retailer",
        "product_id",
        "name",
        "brand",
        "pack_size_text",
        "price_aud",
        "effective_price_aud",
        "unit_price_display",
        "on_special",
        "image_url",
    }
    keys = [(s["retailer"], s["product_id"]) for s in suggestions]
    assert len(keys) == len(set(keys))
    for suggestion in suggestions:
        factor = 0.9 if suggestion["retailer"] == "aldi" else 1
        assert suggestion["effective_price_aud"] == round(suggestion["price_aud"] * factor, 2)


async def test_limit_short_queries_and_disabled_native_stores(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Fewer than three characters is rejected, and disabled stores are never queried."""
    await _setup(hass, stores=["woolworths", "aldi"])
    client = await hass_ws_client(hass)
    with aioresponses(passthrough=["http://127.0.0.1"]) as mocked:
        _mock_native(mocked)
        short = await _call(client, {"type": WS_SEARCH_SUGGESTIONS, "query": "  mi  "})
        assert short["success"] is False
        assert _hosts(mocked) == []

        response = await _call(client, {"type": WS_SEARCH_SUGGESTIONS, "query": "milk", "limit": 2})
        assert len(response["result"]["suggestions"]) == 2
        assert _hosts(mocked) == ["api.aldi.com.au"]


async def test_results_are_cached_for_the_ttl_without_touching_the_price_cache(
    hass: HomeAssistant, hass_ws_client, freezer
) -> None:
    """Repeating a query is free until the TTL passes, and keystrokes never fill storage."""
    entry = await _setup(hass, stores=["aldi"])
    coordinator = hass.data[DOMAIN][entry.entry_id]
    with aioresponses() as mocked:
        _mock_native(mocked)
        first = await coordinator.suggestions.async_search("Milk", 5)
        again = await coordinator.suggestions.async_search("milk ", 5)
        assert again["suggestions"] == first["suggestions"]
        assert len(_hosts(mocked)) == 1
        assert coordinator.store.cache_keys == []

        freezer.tick(timedelta(hours=12))
        await coordinator.suggestions.async_search("milk", 5)
        assert len(_hosts(mocked)) == 1

        freezer.tick(timedelta(seconds=1))
        await coordinator.suggestions.async_search("milk", 5)
        assert len(_hosts(mocked)) == 2


async def test_a_fresh_item_lookup_cache_is_reused(hass: HomeAssistant) -> None:
    """Prices already fetched for a list item answer the same typeahead query."""
    entry = await _setup(hass, stores=["aldi"])
    coordinator = hass.data[DOMAIN][entry.entry_id]
    with aioresponses() as mocked:
        _mock_native(mocked)
        await coordinator._fetch_for_retailer("aldi", "milk", "milk", force=True)
        result = await coordinator.suggestions.async_search("milk", 5)
        assert result["suggestions"]
        assert len(_hosts(mocked)) == 1


async def test_a_challenged_store_returns_partial_results_and_backs_off(
    hass: HomeAssistant, freezer
) -> None:
    """One blocked retailer never hides the others, and is left alone for a minute."""
    entry = await _setup(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    with aioresponses() as mocked:
        mocked.get(ALDI_URL, payload=load_fixture_json("aldi_milk.json"), repeat=True)
        mocked.get(COLES_URL, status=429, repeat=True)
        result = await coordinator.suggestions.async_search("milk", 5)
        assert result["unavailable"] == ["coles"]
        assert {s["retailer"] for s in result["suggestions"]} == {"aldi"}

        result = await coordinator.suggestions.async_search("bread", 5)
        assert result["unavailable"] == ["coles"]
        assert _hosts(mocked).count("www.coles.com.au") == 1

        freezer.tick(timedelta(seconds=61))
        await coordinator.suggestions.async_search("eggs", 5)
        assert _hosts(mocked).count("www.coles.com.au") == 2


async def test_a_slow_store_times_out_alone(hass: HomeAssistant, monkeypatch) -> None:
    """A hanging retailer is cut off while the other one still answers."""
    entry = await _setup(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async def hang(*args: Any) -> None:
        await asyncio.sleep(10)

    monkeypatch.setattr(ColesProvider, "search", hang)
    monkeypatch.setattr(
        "custom_components.au_grocery_compare.suggestions.SUGGESTION_TIMEOUT_SECONDS", 0.05
    )
    with aioresponses() as mocked:
        mocked.get(ALDI_URL, payload=load_fixture_json("aldi_milk.json"))
        result = await coordinator.suggestions.async_search("milk", 5)
    assert result["unavailable"] == ["coles"]
    assert result["suggestions"]


async def test_picking_a_suggestion_prices_the_item_at_once_and_keeps_the_choice(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """The chosen product shows immediately and survives the cross-store comparison."""
    entry = await _setup(hass, stores=["aldi", "coles"])
    coordinator = hass.data[DOMAIN][entry.entry_id]
    lookups: list[str] = []
    coordinator._schedule_debounced_lookup = lookups.append
    client = await hass_ws_client(hass)

    with aioresponses(passthrough=["http://127.0.0.1"]) as mocked:
        _mock_native(mocked)
        found = await _call(client, {"type": WS_SEARCH_SUGGESTIONS, "query": "milk", "limit": 20})
        # Pick the ALDI product the normal ranking would not choose by itself.
        picked = [s for s in found["result"]["suggestions"] if s["retailer"] == "aldi"][-1]

        added = await _call(
            client,
            {
                "type": WS_ADD_ITEM,
                "name": picked["name"],
                "suggestion": {"retailer": "aldi", "product_id": picked["product_id"]},
            },
        )
        item = added["result"]["item"]
        uid = added["result"]["uid"]
        assert item["name"] == picked["name"]
        assert item["matches"]["aldi"]["product_id"] == picked["product_id"]
        assert item["candidates"]["aldi"][0]["product_id"] == picked["product_id"]
        assert item["selected_store"] == "aldi"
        assert item["pinned"] == {}
        assert lookups == [uid]

        await coordinator.async_refresh_prices(uid=uid, force=True)
        stored = coordinator.store.get_item(uid)
        assert stored.matches["aldi"].product_id == picked["product_id"]
        assert "coles" in stored.matches
        assert coordinator.store.get_pinned(stored.normalized_query) is None

        # A later swap replaces the choice instead of being undone by the next refresh.
        other = next(c for c in stored.candidates["aldi"] if c.product_id != picked["product_id"])
        await _call(
            client,
            {
                "type": WS_SELECT_CANDIDATE,
                "uid": uid,
                "retailer": "aldi",
                "product_id": other.product_id,
            },
        )
        await coordinator.async_refresh_prices(uid=uid, force=True)
        assert coordinator.store.get_item(uid).matches["aldi"].product_id == other.product_id

    # The choice survives a restart.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry.entry_id].store.get_item(uid)
    assert reloaded.preferred == {"aldi": other.product_id}


async def test_an_unknown_suggestion_still_adds_the_item(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """After a restart the picked product may be forgotten; the item is added as free text."""
    entry = await _setup(hass)
    hass.data[DOMAIN][entry.entry_id]._schedule_debounced_lookup = lambda uid: None
    client = await hass_ws_client(hass)
    added = await _call(
        client,
        {
            "type": WS_ADD_ITEM,
            "name": "Milk",
            "suggestion": {"retailer": "aldi", "product_id": "gone"},
        },
    )
    assert added["success"]
    assert added["result"]["item"]["matches"] == {}


async def test_an_unknown_list_is_reported(hass: HomeAssistant, hass_ws_client) -> None:
    """A card pointed at a missing entry gets an error rather than silence."""
    await _setup(hass)
    client = await hass_ws_client(hass)
    response = await _call(
        client, {"type": WS_SEARCH_SUGGESTIONS, "query": "milk", "entry_id": "missing"}
    )
    assert response["error"]["code"] == "not_found"


async def test_a_crashing_provider_is_reported_as_unavailable(
    hass: HomeAssistant, monkeypatch
) -> None:
    """An unexpected payload error in one retailer never fails the whole search."""
    entry = await _setup(hass, stores=["coles"])

    async def crash(*args: Any) -> None:
        raise ValueError("unexpected payload")

    monkeypatch.setattr(ColesProvider, "search", crash)
    result = await hass.data[DOMAIN][entry.entry_id].suggestions.async_search("milk", 5)
    assert result["suggestions"] == []
    assert result["unavailable"] == ["coles"]


async def test_swapping_to_a_missing_product_or_item_is_refused(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """A stale card cannot select a product the item no longer holds."""
    entry = await _setup(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    item = await coordinator.async_add_item("milk", trigger_lookup=False)
    client = await hass_ws_client(hass)
    for uid in (item.uid, "missing"):
        response = await _call(
            client,
            {"type": WS_SELECT_CANDIDATE, "uid": uid, "retailer": "aldi", "product_id": "gone"},
        )
        assert response["error"]["code"] == "not_found"


async def test_remembered_queries_are_bounded_and_the_oldest_goes_first(
    hass: HomeAssistant, monkeypatch
) -> None:
    """Typing forever cannot grow memory without limit."""
    entry = await _setup(hass, stores=["aldi"])
    search = hass.data[DOMAIN][entry.entry_id].suggestions
    monkeypatch.setattr(
        "custom_components.au_grocery_compare.suggestions.SUGGESTION_MAX_CACHE_ENTRIES", 2
    )
    with aioresponses() as mocked:
        _mock_native(mocked)
        for query in ("milk", "bread", "eggs"):
            await search.async_search(query, 5)
        await search.async_search("eggs", 5)
        await search.async_search("bread", 5)
        assert len(_hosts(mocked)) == 3
        await search.async_search("milk", 5)
        assert len(_hosts(mocked)) == 4


async def test_unit_price_text_is_rewritten_only_when_a_discount_changes_it(
    hass: HomeAssistant, monkeypatch
) -> None:
    """The retailer's own wording stays unless an effective unit price can be computed."""
    entry = await _setup(
        hass,
        stores=["aldi", "coles"],
        options={CONF_STORE_DISCOUNTS: {"aldi": {"always_on_discount_pct": 10}}},
    )

    def provider_results(store: RetailerId, *products: tuple[str, float | None]):
        async def search(*args: Any) -> ProviderResult:
            return ProviderResult(
                store,
                "ok",
                [
                    ProductCandidate(
                        store,
                        name,
                        name,
                        "",
                        "1L",
                        2.0,
                        unit_price_aud=unit,
                        unit_measure="L",
                        unit_price_display=f"{name} wording",
                    )
                    for name, unit in products
                ],
            )

        return search

    monkeypatch.setattr(
        AldiProvider, "search", provider_results(RetailerId.ALDI, ("known", 2.0), ("unknown", None))
    )
    monkeypatch.setattr(ColesProvider, "search", provider_results(RetailerId.COLES, ("full", 2.0)))
    result = await hass.data[DOMAIN][entry.entry_id].suggestions.async_search("milk", 5)
    assert {s["name"]: s["unit_price_display"] for s in result["suggestions"]} == {
        "known": "$1.80 / L",
        "unknown": "unknown wording",
        "full": "full wording",
    }


async def test_picked_private_label_uses_clean_cross_store_query_and_skips_picked_store(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    """Picking a private-label suggestion searches other stores cleanly and skips re-fetching itself."""
    entry = await _setup(hass, stores=["aldi", "coles"])
    coordinator = hass.data[DOMAIN][entry.entry_id]
    # Pre-seed a permanent pin under the clean generic query to verify pin alignment.
    pinned_coles = ProductCandidate(
        RetailerId.COLES, "c-pinned", "Coles Full Cream Milk 2L", "Coles", "2L", 3.40
    )
    coordinator.store.pin_match("full cream milk 2l", RetailerId.COLES, pinned_coles)
    coordinator._schedule_debounced_lookup = lambda uid: None

    called_queries: list[tuple[RetailerId, str]] = []

    async def fake_aldi_search(self, query: str, postcode: str, limit: int) -> ProviderResult:
        called_queries.append((RetailerId.ALDI, query))
        return ProviderResult(
            RetailerId.ALDI,
            "ok",
            [
                ProductCandidate(
                    RetailerId.ALDI,
                    "a-farmdale",
                    "Farmdale Full Cream Milk 2L",
                    "Farmdale",
                    "2 l",
                    3.39,
                    unit_price_aud=1.70,
                    unit_measure="L",
                    unit_price_display="$1.70 / L",
                )
            ],
        )

    async def fake_coles_search(self, query: str, postcode: str, limit: int) -> ProviderResult:
        called_queries.append((RetailerId.COLES, query))
        return ProviderResult(
            RetailerId.COLES,
            "ok",
            [
                ProductCandidate(
                    RetailerId.COLES,
                    "c-other",
                    "Coles Light Milk 2L",
                    "Coles",
                    "2L",
                    3.35,
                    unit_price_aud=1.68,
                    unit_measure="L",
                    unit_price_display="$1.68 / L",
                ),
                pinned_coles,
            ],
        )

    monkeypatch.setattr(AldiProvider, "search", fake_aldi_search)
    monkeypatch.setattr(ColesProvider, "search", fake_coles_search)

    client = await hass_ws_client(hass)
    found = await _call(client, {"type": WS_SEARCH_SUGGESTIONS, "query": "milk", "limit": 8})
    picked = next(s for s in found["result"]["suggestions"] if s["retailer"] == "aldi")
    called_queries.clear()

    added = await _call(
        client,
        {
            "type": WS_ADD_ITEM,
            "name": picked["name"],
            "search_query": "milk",
            "suggestion": {"retailer": "aldi", "product_id": picked["product_id"]},
        },
    )
    item = added["result"]["item"]
    uid = added["result"]["uid"]
    assert item["name"] == "Farmdale Full Cream Milk 2L"
    assert item["search_query"] == "Full Cream Milk 2L"
    assert item["normalized_query"] == "full cream milk 2l"
    assert item["searching_stores"] == ["coles"]
    assert item["pending_lookup"] is True
    assert item["pinned"] == {"coles": "c-pinned"}

    # Initial non-forced lookup skips ALDI and queries Coles with the clean store-agnostic query.
    await coordinator._async_lookup_uids([uid], force=False)
    assert called_queries == [(RetailerId.COLES, "Full Cream Milk 2L")]
    stored = coordinator.store.get_item(uid)
    assert stored is not None
    assert stored.matches[RetailerId.ALDI].product_id == "a-farmdale"
    assert stored.matches[RetailerId.COLES].product_id == "c-pinned"
    assert coordinator._searching_stores.get(uid) is None


async def test_add_item_reuses_fresh_typeahead_cache_without_duplicate_requests(
    hass: HomeAssistant,
) -> None:
    """Typing a query and adding it reuses fresh suggestion results instead of fetching twice."""
    entry = await _setup(hass, stores=["aldi", "coles"])
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._schedule_debounced_lookup = lambda uid: None

    with aioresponses() as mocked:
        _mock_native(mocked)
        await coordinator.suggestions.async_search("milk", 8)
        assert _hosts(mocked) == ["api.aldi.com.au", "www.coles.com.au"]
        # Suggestion search still leaves persistent storage untouched.
        assert coordinator.store.cache_keys == []

        item = await coordinator.async_add_item("milk")
        await coordinator._async_lookup_uids([item.uid], force=False)
        # Zero extra HTTP calls to ALDI or Coles!
        assert _hosts(mocked) == ["api.aldi.com.au", "www.coles.com.au"]
        assert RetailerId.ALDI in item.matches
        assert RetailerId.COLES in item.matches


async def test_progressive_per_store_streaming_and_searching_stores_broadcasts(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    """Fast stores broadcast results immediately while slower stores still report searching_stores."""
    entry = await _setup(hass, stores=["aldi", "coles"])
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._schedule_debounced_lookup = lambda uid: None

    coles_gate = asyncio.Event()

    async def fast_aldi(self, query: str, postcode: str, limit: int) -> ProviderResult:
        return ProviderResult(
            RetailerId.ALDI,
            "ok",
            [ProductCandidate(RetailerId.ALDI, "a1", "Farmdale Milk 2L", "Farmdale", "2L", 3.39)],
        )

    async def slow_coles(self, query: str, postcode: str, limit: int) -> ProviderResult:
        await coles_gate.wait()
        return ProviderResult(
            RetailerId.COLES,
            "ok",
            [ProductCandidate(RetailerId.COLES, "c1", "Coles Milk 2L", "Coles", "2L", 3.40)],
        )

    monkeypatch.setattr(AldiProvider, "search", fast_aldi)
    monkeypatch.setattr(ColesProvider, "search", slow_coles)

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": WS_SUBSCRIBE})
    assert (await client.receive_json())["success"]
    _initial = await client.receive_json()

    item = await coordinator.async_add_item("milk")
    add_event = (await client.receive_json())["event"]
    assert add_event["items"][0]["searching_stores"] == ["aldi", "coles"]
    assert add_event["items"][0]["pending_lookup"] is True
    assert add_event["pending_lookup_uids"] == [item.uid]

    lookup_task = asyncio.create_task(coordinator._async_lookup_uids([item.uid], force=False))

    # Consume start broadcast, then wait for ALDI completion while Coles is still blocked!
    partial_event = None
    for _ in range(3):
        ev = (await client.receive_json())["event"]
        it = ev["items"][0]
        if "aldi" in it["matches"]:
            partial_event = it
            break
    assert partial_event is not None
    assert "aldi" in partial_event["matches"]
    assert "coles" not in partial_event["matches"]
    assert partial_event["searching_stores"] == ["coles"]
    assert partial_event["pending_lookup"] is True

    # Now release Coles and confirm final broadcast clears searching_stores.
    coles_gate.set()
    await lookup_task
    final_event = (await client.receive_json())["event"]["items"][0]
    assert "aldi" in final_event["matches"]
    assert "coles" in final_event["matches"]
    assert final_event["searching_stores"] == []
    assert final_event["pending_lookup"] is False


async def test_startup_provider_health_is_honest_before_first_lookup(hass: HomeAssistant) -> None:
    """Unverified stores start 'unchecked' and unconfigured direct Woolworths starts 'blocked'."""
    default_entry = await _setup(hass, stores=["woolworths", "coles", "aldi"])
    default_coord = hass.data[DOMAIN][default_entry.entry_id]
    assert default_coord.provider_health[RetailerId.ALDI].status == "unchecked"
    assert default_coord.provider_health[RetailerId.COLES].status == "unchecked"
    assert default_coord.provider_health[RetailerId.WOOLWORTHS].status == "blocked"
    assert default_coord.overall_provider_status == "degraded"

    apify_entry = await _setup(
        hass,
        stores=["woolworths", "coles", "aldi"],
        options={
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_WOOLWORTHS_ONLY,
            CONF_APIFY_ACTOR_ID: "owner~actor",
            CONF_BYO_TOKEN: "example-token",
        },
    )
    apify_coord = hass.data[DOMAIN][apify_entry.entry_id]
    assert apify_coord.provider_health[RetailerId.WOOLWORTHS].status == "unchecked"
    assert apify_coord.provider_health[RetailerId.WOOLWORTHS].source == "apify"
    assert apify_coord.provider_health[RetailerId.COLES].status == "unchecked"
    assert apify_coord.provider_health[RetailerId.ALDI].status == "unchecked"
    assert apify_coord.overall_provider_status == "unchecked"
