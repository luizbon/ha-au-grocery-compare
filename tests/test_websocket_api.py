"""Integration tests for AU Grocery Compare WebSocket API commands."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest
from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.au_grocery_compare.const import (
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_ENABLED_STORES,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_STORE_DISCOUNTS,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    SERVICE_MARK_MONTHLY_DISCOUNT_USED,
    WS_ADD_ITEM,
    WS_CLEAR_BOUGHT,
    WS_MARK_MONTHLY_DISCOUNT_USED,
    WS_REFRESH,
    WS_REMOVE_ITEM,
    WS_SELECT_CANDIDATE,
    WS_SET_MONTHLY_DISCOUNT_TRIP,
    WS_SUBSCRIBE,
    WS_TOGGLE_BOUGHT,
    WS_UNPIN_MATCH,
    WS_UPDATE_ITEM,
)
from custom_components.au_grocery_compare.models import GroceryItem, ProductCandidate, RetailerId
from tests.conftest import load_fixture_json, load_fixture_text


async def test_websocket_full_lifecycle_and_credential_redaction(
    hass: HomeAssistant,
    hass_ws_client,
) -> None:
    """Exercise all 9 WS commands, verify pin retention, and confirm BYO token never leaks."""
    secret_token = "super-secret-byo-token-do-not-leak"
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
        },
    )
    entry.add_to_hass(hass)

    wow_payload = load_fixture_json("woolworths_milk.json")
    coles_html = load_fixture_text("coles_search.html")
    aldi_payload = load_fixture_json("aldi_milk.json")

    with aioresponses(passthrough=["http://127.0.0.1"]) as mocked:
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
            repeat=True,
        )
        mocked.get(
            re.compile(r"https://api\.aldi\.com\.au/v3/product-search.*"),
            payload=aldi_payload,
            repeat=True,
        )

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        client = await hass_ws_client(hass)

        # 1. Subscribe
        await client.send_json({"id": 1, "type": WS_SUBSCRIBE})
        sub_res = await client.receive_json()
        assert sub_res["success"] is True
        initial_event = await client.receive_json()
        assert initial_event["type"] == "event"
        assert secret_token not in json.dumps(initial_event)

        # 2. Add item
        await client.send_json(
            {"id": 2, "type": WS_ADD_ITEM, "name": "Full Cream Milk 2L", "quantity": 2}
        )
        add_res = await client.receive_json()
        # Drain event if pushed before/after result
        if add_res["type"] == "event":
            add_res = await client.receive_json()
        assert add_res["success"] is True
        uid = add_res["result"]["uid"]

        # 3. Refresh prices
        await client.send_json({"id": 3, "type": WS_REFRESH, "uid": uid, "force": True})
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True

        # 4. Select candidate & pin Woolworths Dairy Farmers (107379)
        await client.send_json(
            {
                "id": 4,
                "type": WS_SELECT_CANDIDATE,
                "uid": uid,
                "retailer": "woolworths",
                "product_id": "107379",
                "pin": True,
            }
        )
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True
        assert res["result"]["item"]["matches"]["woolworths"]["product_id"] == "107379"
        assert res["result"]["item"]["pinned"]["woolworths"] == "107379"

        # 5. Update item (override store to woolworths)
        await client.send_json(
            {
                "id": 5,
                "type": WS_UPDATE_ITEM,
                "uid": uid,
                "quantity": 3,
                "selected_store": "woolworths",
            }
        )
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True
        assert res["result"]["item"]["quantity"] == 3
        assert res["result"]["item"]["selected_store"] == "woolworths"

        # 6. Toggle bought
        await client.send_json(
            {
                "id": 6,
                "type": WS_TOGGLE_BOUGHT,
                "uid": uid,
                "bought": True,
                "bought_store": "woolworths",
            }
        )
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True
        assert res["result"]["item"]["bought"] is True
        assert res["result"]["item"]["bought_store"] == "woolworths"

        # 7. Clear bought (must preserve pinned match!)
        await client.send_json({"id": 7, "type": WS_CLEAR_BOUGHT})
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True
        assert res["result"]["removed"] == 1

        # Re-add same query and refresh: pinned product 107379 should automatically apply!
        await client.send_json({"id": 8, "type": WS_ADD_ITEM, "name": "Full Cream Milk 2L"})
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        uid2 = res["result"]["uid"]

        await client.send_json({"id": 9, "type": WS_REFRESH, "uid": uid2, "force": True})
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True
        payload = res["result"]
        assert secret_token not in json.dumps(payload)
        readded_item = next(i for i in payload["items"] if i["uid"] == uid2)
        assert readded_item["matches"]["woolworths"]["product_id"] == "107379"

        # 8. Unpin match
        await client.send_json(
            {
                "id": 10,
                "type": WS_UNPIN_MATCH,
                "normalized_query": "full cream milk 2l",
                "retailer": "woolworths",
            }
        )
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True

        # 9. Remove item
        await client.send_json({"id": 11, "type": WS_REMOVE_ITEM, "uid": uid2})
        res = await client.receive_json()
        while res["type"] == "event":
            res = await client.receive_json()
        assert res["success"] is True


async def test_monthly_voucher_websocket_service_reload_and_local_reset(
    hass: HomeAssistant, hass_ws_client, hass_admin_user, freezer
) -> None:
    """Voucher commands persist across reloads and publish changes automatically on reset day."""
    # Both retailers reset at local midnight AEDT, while UTC is still the prior day.
    await hass.config.async_set_time_zone("Australia/Sydney")
    freezer.move_to(datetime(2027, 1, 14, 12, 59, 50, tzinfo=UTC))
    coles = RetailerId.COLES
    aldi = RetailerId.ALDI
    entry = MockConfigEntry(
        domain=DOMAIN,
        options={
            CONF_STORE_DISCOUNTS: {
                coles: {
                    "always_on_discount_pct": 5,
                    "monthly_discount_pct": 10,
                    "cap_aud": 15,
                    "min_basket_aud": 100,
                    "reset_day": 15,
                },
                aldi: {"monthly_discount_pct": 10, "reset_day": 15},
            }
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sensor_id = "sensor.au_grocery_monthly_discount_opportunity"
    assert hass.states.get(sensor_id).state == "none"
    coordinator = hass.data[DOMAIN][entry.entry_id]
    for uid in ("rice", "oil"):
        coordinator.store.upsert_item(
            GroceryItem(
                uid=uid,
                name=uid,
                normalized_query=uid,
                matches={coles: ProductCandidate(coles, uid, uid, "", "", 120)},
            )
        )
    await coordinator.async_update_item("rice", quantity=1)
    state = hass.states.get(sensor_id)
    assert state.state == "coles"
    assert {
        key: state.attributes[key]
        for key in (
            "discount_pct",
            "estimated_savings_aud",
            "store_basket_aud",
            "all_at_store_total_aud",
            "beats_split_by_aud",
            "used_this_period",
            "resets_on",
        )
    } == {
        "discount_pct": 10,
        "estimated_savings_aud": 15,
        "store_basket_aud": 228,
        "all_at_store_total_aud": 213,
        "beats_split_by_aud": 15,
        "used_this_period": False,
        "resets_on": "2027-01-15",
    }

    refresh_token = await hass.auth.async_create_refresh_token(
        hass_admin_user, "https://example.test"
    )
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh_token))

    async def command(cmd_id, command, retailer=coles, **kwargs):
        await client.send_json({"id": cmd_id, "type": command, "retailer": retailer, **kwargs})
        return await client.receive_json()

    result = await command(1, WS_SET_MONTHLY_DISCOUNT_TRIP, apply=True)
    assert result["success"]
    summary = result["result"]["summary"]
    assert summary["split_total_aud"] == 213
    assert summary["store_totals_aud"]["coles"] == 213
    assert summary["monthly_opportunities"]["coles"]["applied_for_trip"]
    assert result["result"]["items"][0]["matches"]["coles"]["effective_price_aud"] == 114

    assert await hass.config_entries.async_reload(entry.entry_id)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.summary.monthly_opportunities[coles].voucher.applied_for_trip
    assert coordinator.summary.split_total_aud == 213
    await coordinator.async_toggle_bought("rice", bought=True)
    assert coordinator.summary.by_store_buckets[coles].bought_total_aud == pytest.approx(106.5)

    result = await command(2, WS_MARK_MONTHLY_DISCOUNT_USED, used=True)
    assert result["success"]
    assert result["result"]["summary"]["monthly_opportunities"]["coles"]["used_this_period"]
    assert hass.states.get(sensor_id).state == "none"
    assert await coordinator.async_clear_bought() == 1
    assert await hass.config_entries.async_reload(entry.entry_id)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.summary.monthly_opportunities[coles].voucher.used_this_period
    assert (await command(3, WS_SET_MONTHLY_DISCOUNT_TRIP, apply=True))["error"][
        "code"
    ] == "invalid_voucher"
    assert (await command(4, WS_MARK_MONTHLY_DISCOUNT_USED, "woolworths", used=True))["error"][
        "code"
    ] == "invalid_voucher"

    result = await command(5, WS_MARK_MONTHLY_DISCOUNT_USED, used=False)
    assert result["success"]
    assert hass.states.get(sensor_id).state == "coles"
    assert await hass.config_entries.async_reload(entry.entry_id)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert not coordinator.summary.monthly_opportunities[coles].voucher.used_this_period
    assert not coordinator.summary.monthly_opportunities[coles].voucher.applied_for_trip
    assert (await command(6, WS_SET_MONTHLY_DISCOUNT_TRIP, aldi, apply=True))["success"]

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MARK_MONTHLY_DISCOUNT_USED,
            {"retailer": coles, "entry_id": "unknown"},
            blocking=True,
        )
    await hass.services.async_call(
        DOMAIN,
        SERVICE_MARK_MONTHLY_DISCOUNT_USED,
        {"retailer": coles, "entry_id": entry.entry_id},
        blocking=True,
    )
    assert hass.states.get(sensor_id).state == "none"
    assert coordinator.summary.monthly_opportunities[aldi].voucher.applied_for_trip

    await client.send_json({"id": 7, "type": WS_SUBSCRIBE})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["summary"]["recommended_retailer"] is None
    reset = datetime(2027, 1, 14, 13, tzinfo=UTC)
    freezer.move_to(reset)
    async_fire_time_changed(hass, reset)
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id).state == "coles"
    assert hass.states.get(sensor_id).attributes["resets_on"] == "2027-02-15"
    event = await client.receive_json()
    assert event["event"]["summary"]["recommended_retailer"] == "coles"
    assert not event["event"]["summary"]["monthly_opportunities"]["aldi"]["applied_for_trip"]
    await hass.config_entries.async_unload(entry.entry_id)
    assert not hass.services.has_service(DOMAIN, SERVICE_MARK_MONTHLY_DISCOUNT_USED)
