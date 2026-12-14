"""Integration tests: watch list, daily monitor, batched Apify runs, sensors, events, history."""

from __future__ import annotations

import re
from datetime import date, datetime, time
from typing import Any

import aiohttp
import pytest
from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.au_grocery_compare.const import (
    CONF_APIFY_ACTOR_ID,
    CONF_APIFY_TOKEN,
    CONF_BYO_ENABLED,
    CONF_BYO_URL,
    CONF_DEALS_MIN_DISCOUNT_PCT,
    CONF_DEALS_MONTHLY_RUN_CAP,
    CONF_DEALS_NOTIFY_SERVICE,
    CONF_DEALS_RENOTIFY,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    EVENT_DEAL_FOUND,
    EXTERNAL_MODE_APIFY,
    ROUTING_ALL_ENABLED,
    SERVICE_CHECK_DEALS,
    WS_ADD_ITEM,
    WS_ADD_WATCH,
    WS_CHECK_DEALS,
    WS_REMOVE_WATCH,
)
from custom_components.au_grocery_compare.coordinator import GroceryCompareCoordinator
from custom_components.au_grocery_compare.models import ProductCandidate, RetailerId
from custom_components.au_grocery_compare.providers import ApifyProvider, RetailerThrottler
from tests.conftest import load_fixture_text

APIFY_URL = re.compile(r"https://api\.apify\.com/v2/acts/.*/run-sync-get-dataset-items.*")
TOKEN = "apify_monitor_secret_token"


def dataset(price: float, was: float | None, **extra: Any) -> list[dict[str, Any]]:
    item: dict[str, Any] = {
        "retailer": "woolworths",
        "stockcode": "888",
        "name": "Cadbury Dairy Milk Chocolate 180g",
        "price": price,
        "packSize": "180g",
        "inStock": True,
        **extra,
    }
    if was is not None:
        item["wasPrice"] = was
    return [item]


async def setup_entry(hass: HomeAssistant, **options: Any) -> GroceryCompareCoordinator:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: ["woolworths"],
        },
        options={
            CONF_THROTTLE_SECONDS: 0.0,
            CONF_BYO_ENABLED: True,
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_EXTERNAL_ROUTING: ROUTING_ALL_ENABLED,
            CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
            CONF_APIFY_TOKEN: TOKEN,
            **options,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def test_apify_batches_all_terms_into_one_run_and_reads_promo_fields() -> None:
    items = dataset(
        3.0, 6.0, promotionText="Half Price", specialEndDate="2026-12-24", store="woolworths"
    )
    async with aiohttp.ClientSession() as session:
        with aioresponses() as mocked:
            mocked.post(APIFY_URL, payload=items)
            provider = ApifyProvider(
                session,
                RetailerId.WOOLWORTHS,
                "serenido~au-supermarket-prices",
                TOKEN,
                RetailerThrottler(0.0),
            )
            result = await provider.search_terms(["milk", "bread", "eggs"], "2000", 5)
            calls = next(iter(mocked.requests.values()))
    assert len(calls) == 1
    assert calls[0].kwargs["json"]["searchTerms"] == ["milk", "bread", "eggs"]
    candidate = result.candidates[0]
    assert (candidate.promo_text, candidate.promo_ends_at) == ("Half Price", "2026-12-24")


async def test_watch_check_creates_deal_sensor_event_and_one_run(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass)
    events: list[Any] = []
    hass.bus.async_listen(EVENT_DEAL_FOUND, events.append)
    await coordinator.async_add_watch("woolworths", "Dairy Milk 180g", query="dairy milk")
    await coordinator.async_add_item("bread", trigger_lookup=False)
    await hass.async_block_till_done()

    with aioresponses() as mocked:
        mocked.post(
            APIFY_URL,
            payload=dataset(3.0, 6.0, promotionText="Half Price", specialEndDate="2026-12-24"),
        )
        await coordinator.monitor.async_check()
        await hass.async_block_till_done()
        calls = next(iter(mocked.requests.values()))

    assert len(calls) == 1
    assert sorted(calls[0].kwargs["json"]["searchTerms"]) == ["bread", "dairy milk"]
    state = hass.states.get("sensor.au_grocery_watch_dairy_milk_180g_woolworths")
    assert state is not None and state.state == "on_deal"
    assert state.attributes["price"] == 3.0
    assert state.attributes["was_price"] == 6.0
    assert state.attributes["saving"] == 3.0
    assert state.attributes["deal_ends"] == "2026-12-24"
    assert state.attributes["store"] == "woolworths"
    assert hass.states.get("sensor.au_grocery_deals_on_now").state == "1"
    assert len(events) == 1 and events[0].data["percent_off"] == 50.0
    assert coordinator.monitor.runs_used == 1


async def test_deal_is_announced_once_unless_renotify_or_it_ends(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass)
    events: list[Any] = []
    hass.bus.async_listen(EVENT_DEAL_FOUND, events.append)
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")

    async def check(payload: list[dict[str, Any]]) -> None:
        with aioresponses() as mocked:
            mocked.post(APIFY_URL, payload=payload)
            await coordinator.monitor.async_check()
        await hass.async_block_till_done()

    await check(dataset(3.0, 6.0))
    await check(dataset(3.0, 6.0))
    assert len(events) == 1
    await check(dataset(6.0, None))
    state = hass.states.get("sensor.au_grocery_watch_dairy_milk_woolworths")
    assert state.state == "regular"
    await check(dataset(3.0, 6.0))
    assert len(events) == 2


async def test_renotify_repeats_and_notify_service_is_called(hass: HomeAssistant) -> None:
    calls = async_mock_service(hass, "notify", "mobile_app_owner")
    coordinator = await setup_entry(
        hass, **{CONF_DEALS_RENOTIFY: True, CONF_DEALS_NOTIFY_SERVICE: "notify.mobile_app_owner"}
    )
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    for _ in range(2):
        with aioresponses() as mocked:
            mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
            await coordinator.monitor.async_check()
        await hass.async_block_till_done()
    assert len(calls) == 2
    assert "$3.00" in calls[0].data["message"] and "Woolworths" in calls[0].data["message"]


async def test_threshold_is_adjustable(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass, **{CONF_DEALS_MIN_DISCOUNT_PCT: 20})
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=dataset(4.0, 5.0))
        await coordinator.monitor.async_check()
    assert coordinator.store.watch_state(coordinator.store.watches[0].watch_id).deal is not None


async def test_monthly_run_cap_skips_quietly(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass, **{CONF_DEALS_MONTHLY_RUN_CAP: 1})
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
        await coordinator.monitor.async_check()
        await coordinator.monitor.async_check()
        assert len(next(iter(mocked.requests.values()))) == 1
    assert coordinator.monitor.runs_used == 1
    assert hass.states.get("sensor.au_grocery_deals_on_now").attributes["monthly_run_cap"] == 1


async def test_failed_run_keeps_last_known_state(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass)
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
        mocked.post(APIFY_URL, status=500)
        await coordinator.monitor.async_check()
        await coordinator.monitor.async_check()
    state = coordinator.store.watch_state(coordinator.store.watches[0].watch_id)
    assert state.deal is not None


async def test_history_builds_daily_and_shows_when_item_is_added_back(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    coordinator = await setup_entry(hass)
    first = await coordinator.async_add_item("dairy milk 180g", trigger_lookup=False)
    first.matches[RetailerId.WOOLWORTHS] = ProductCandidate(
        RetailerId.WOOLWORTHS, "888", "Cadbury Dairy Milk Chocolate 180g", "", "180g", 6.0
    )
    readings = [
        (date(2026, 12, 10), 6.0, None),
        (date(2026, 12, 11), 3.0, 6.0),
        (date(2026, 12, 12), 5.8, None),
    ]
    for day, price, was in readings:
        monkeypatch.setattr(
            "custom_components.au_grocery_compare.monitor.dt_util.now",
            lambda day=day: datetime.combine(day, time(6)),
        )
        with aioresponses() as mocked:
            mocked.post(APIFY_URL, payload=dataset(price, was))
            await coordinator.monitor.async_check()

    # Bought and cleared, then added back and matched to the same product
    await coordinator.async_remove_item(first.uid)
    again = await coordinator.async_add_item("dairy milk 180g", trigger_lookup=False)
    again.matches[RetailerId.WOOLWORTHS] = ProductCandidate(
        RetailerId.WOOLWORTHS, "888", "Cadbury Dairy Milk Chocolate 180g", "", "180g", 5.8
    )
    history = coordinator.get_frontend_payload()["items"][0]["history"]["woolworths"]
    assert history["lowest"] == 3.0
    assert history["current"] == 5.8
    assert history["last_deal"] == "2026-12-11"
    assert history["series"] == [6.0, 3.0, 5.8]


async def test_websocket_watch_commands_and_card_payload(
    hass: HomeAssistant, hass_ws_client
) -> None:
    coordinator = await setup_entry(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": WS_ADD_WATCH, "retailer": "woolworths", "name": " Milk "}
    )
    reply = await client.receive_json()
    assert reply["success"] and reply["result"]["watch"]["name"] == "Milk"
    watch_id = reply["result"]["watch"]["watch_id"]
    await client.send_json_auto_id({"type": WS_ADD_WATCH, "retailer": "woolworths", "name": "milk"})
    again = await client.receive_json()
    assert again["result"]["watch"]["watch_id"] == watch_id
    assert len(coordinator.store.watches) == 1

    await client.send_json_auto_id({"type": WS_ADD_WATCH, "retailer": "nope", "name": "x"})
    assert not (await client.receive_json())["success"]

    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
        await client.send_json_auto_id({"type": WS_CHECK_DEALS})
        checked = await client.receive_json()
    assert checked["success"]
    assert [w["watch_id"] for w in checked["result"]["watches"] if w["on_deal"]] == [watch_id]

    # The card adds a deal to the list with its existing add-item command
    deal = checked["result"]["watches"][0]["product"]
    await client.send_json_auto_id(
        {
            "type": WS_ADD_ITEM,
            "name": deal["name"],
            "suggestion": {"retailer": "woolworths", "product_id": deal["product_id"]},
        }
    )
    added = await client.receive_json()
    assert added["success"]
    assert added["result"]["item"]["matches"]["woolworths"]["price_aud"] == 3.0

    await client.send_json_auto_id({"type": WS_REMOVE_WATCH, "watch_id": watch_id})
    assert (await client.receive_json())["result"] == {"removed": True}
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert not [e for e in registry.entities.values() if e.unique_id.endswith(f"_watch_{watch_id}")]
    await client.send_json_auto_id({"type": WS_REMOVE_WATCH, "watch_id": watch_id})
    assert (await client.receive_json())["result"] == {"removed": False}


async def test_watch_added_from_known_product_is_seeded_without_a_run(
    hass: HomeAssistant,
) -> None:
    coordinator = await setup_entry(hass)
    known = ProductCandidate(RetailerId.WOOLWORTHS, "888", "Dairy Milk", "", "180g", 3.0, 6.0, True)
    coordinator.suggestions.offer(known)
    watch = await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    assert coordinator.store.watch_state(watch.watch_id).deal is not None


async def test_service_runs_check_and_state_persists_across_reload(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass)
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
        await hass.services.async_call(DOMAIN, SERVICE_CHECK_DEALS, {}, blocking=True)
    entry_id = coordinator.entry.entry_id
    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry_id]
    assert reloaded.monitor.runs_used == 1
    assert reloaded.store.watch_state(reloaded.store.watches[0].watch_id).deal is not None
    assert hass.states.get("sensor.au_grocery_watch_dairy_milk_woolworths").state == "on_deal"


async def test_check_is_due_by_day_and_startup_catches_up_a_missed_run(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    coordinator = await setup_entry(hass, monitor_check_days=2, monitor_check_time="06:00:00")
    monitor = coordinator.monitor
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    monkeypatch.setattr(
        "custom_components.au_grocery_compare.monitor.dt_util.now",
        lambda: datetime(2026, 12, 13, 7, 0),
    )
    assert monitor._is_due(datetime(2026, 12, 13, 7, 0))
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
        monitor._on_startup(datetime(2026, 12, 13, 7, 0))
        await hass.async_block_till_done()
    assert monitor.runs_used == 1
    assert not monitor._is_due(datetime(2026, 12, 14, 6, 0))
    assert monitor._is_due(datetime(2026, 12, 15, 6, 0))

    with aioresponses():
        monitor._on_schedule(datetime(2026, 12, 13, 6, 0))  # not due: no run, no request
        await hass.async_block_till_done()
    assert monitor.runs_used == 1


async def test_startup_before_the_daily_time_does_not_run_early(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    coordinator = await setup_entry(hass, monitor_check_time="06:00:00")
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    monkeypatch.setattr(
        "custom_components.au_grocery_compare.monitor.dt_util.now",
        lambda: datetime(2026, 12, 13, 5, 0),
    )
    with aioresponses():
        coordinator.monitor._on_startup(datetime(2026, 12, 13, 5, 0))
        await hass.async_block_till_done()
    assert coordinator.monitor.runs_used == 0


async def test_nothing_tracked_means_no_run(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(hass)
    with aioresponses() as mocked:
        await coordinator.monitor.async_check()
        assert not mocked.requests
    assert coordinator.monitor.runs_used == 0


COLES_URL = re.compile(r"https://www\.coles\.com\.au/search/products.*")


async def test_direct_store_is_checked_per_term_without_any_apify_run(
    hass: HomeAssistant,
) -> None:
    coordinator = await setup_entry(hass, **{CONF_EXTERNAL_ROUTING: "woolworths_only"})
    hass.config_entries.async_update_entry(
        coordinator.entry, data={**coordinator.entry.data, CONF_ENABLED_STORES: ["coles"]}
    )
    await coordinator.async_add_watch("coles", "Milk", query="milk")
    await coordinator.async_add_watch("coles", "Bread", query="bread")
    with aioresponses() as mocked:
        mocked.get(COLES_URL, body=load_fixture_text("coles_search.html"), repeat=True)
        await coordinator.monitor.async_check()
        assert sum(len(calls) for calls in mocked.requests.values()) == 2
    assert coordinator.monitor.runs_used == 0
    assert len(coordinator.store.history) >= 1


async def test_blocked_fallback_uses_one_apify_run_when_direct_returns_nothing(
    hass: HomeAssistant,
) -> None:
    coordinator = await setup_entry(hass, **{CONF_EXTERNAL_ROUTING: "blocked_fallback"})
    await coordinator.async_add_watch("woolworths", "Dairy Milk", product_id="888")
    with aioresponses() as mocked:
        mocked.get(re.compile(r"https://www\.woolworths\.com\.au/.*"), status=403, repeat=True)
        mocked.post(APIFY_URL, payload=dataset(3.0, 6.0))
        await coordinator.monitor.async_check()
    assert coordinator.monitor.runs_used == 1
    assert coordinator.store.watch_state(coordinator.store.watches[0].watch_id).deal is not None


async def test_custom_rest_counts_each_call_against_the_cap(hass: HomeAssistant) -> None:
    coordinator = await setup_entry(
        hass,
        **{
            CONF_EXTERNAL_PROVIDER_MODE: "custom_rest",
            CONF_BYO_URL: "https://example.test/prices",
            CONF_DEALS_MONTHLY_RUN_CAP: 1,
        },
    )
    await coordinator.async_add_watch("woolworths", "Milk", query="milk")
    await coordinator.async_add_watch("woolworths", "Bread", query="bread")
    with aioresponses() as mocked:
        mocked.post(
            re.compile(r"https://example\.test/prices.*"),
            payload={"woolworths": []},
            repeat=True,
        )
        mocked.get(re.compile(r"https://example\.test/prices.*"), payload={}, repeat=True)
        await coordinator.monitor.async_check()
        assert sum(len(calls) for calls in mocked.requests.values()) == 1
    assert coordinator.monitor.runs_used == 1
