"""Integration tests for AU Grocery Compare WebSocket API commands."""

from __future__ import annotations

import json
import re

from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_ENABLED_STORES,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    WS_ADD_ITEM,
    WS_CLEAR_BOUGHT,
    WS_REFRESH,
    WS_REMOVE_ITEM,
    WS_SELECT_CANDIDATE,
    WS_SUBSCRIBE,
    WS_TOGGLE_BOUGHT,
    WS_UNPIN_MATCH,
    WS_UPDATE_ITEM,
)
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
