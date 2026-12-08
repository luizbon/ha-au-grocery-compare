"""Store options edited from the card: validation, persistence and live recalculation."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    CONF_BYO_TOKEN,
    CONF_ENABLED_STORES,
    CONF_POSTCODE,
    CONF_RANKING_MODE,
    CONF_STORE_DISCOUNTS,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    RANKING_PACK_PRICE,
    WS_SUBSCRIBE,
    WS_UPDATE_STORE_OPTIONS,
)
from custom_components.au_grocery_compare.models import GroceryItem, ProductCandidate, RetailerId

COLES = RetailerId.COLES
ALDI = RetailerId.ALDI
SECRET = "example-secret-token"

V020_COLES_DISCOUNT = {
    "always_on_discount_pct": 5.0,
    "monthly_discount_pct": 10.0,
    "cap_aud": 15.0,
    "min_basket_aud": 100.0,
    "min_savings_aud": 5.0,
    "reset_day": 15,
}


async def _setup(hass: HomeAssistant, options: dict[str, Any] | None = None) -> MockConfigEntry:
    """Set up an entry shaped like the ones v0.2.0 saved."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={CONF_POSTCODE: "2000", CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"]},
        options={CONF_THROTTLE_SECONDS: 0.0, CONF_BYO_TOKEN: SECRET, **(options or {})},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _item(prices: dict[RetailerId, float]) -> GroceryItem:
    matches = {
        store: ProductCandidate(store, f"{store}-1", f"{store} rice", "", "1kg", price)
        for store, price in prices.items()
    }
    return GroceryItem(
        uid="rice",
        name="rice",
        normalized_query="rice",
        matches=matches,
        candidates={store: [candidate] for store, candidate in matches.items()},
    )


async def _call(client, message: dict[str, Any]) -> dict[str, Any]:
    await client.send_json_auto_id(message)
    response = await client.receive_json()
    while response["type"] == "event":
        response = await client.receive_json()
    return response


async def test_v020_options_are_exposed_to_the_card_unchanged(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """An upgraded entry keeps every setting and the card receives them without secrets."""
    await _setup(
        hass,
        {
            CONF_POSTCODE: "3000",
            CONF_RANKING_MODE: RANKING_PACK_PRICE,
            CONF_STORE_DISCOUNTS: {"coles": V020_COLES_DISCOUNT},
        },
    )
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": WS_SUBSCRIBE})
    assert (await client.receive_json())["success"]
    payload = (await client.receive_json())["event"]

    assert payload["postcode"] == "3000"
    assert payload["ranking_mode"] == RANKING_PACK_PRICE
    assert payload["store_discounts"]["coles"] == V020_COLES_DISCOUNT
    assert payload["store_discounts"]["aldi"]["always_on_discount_pct"] == 0
    assert payload["store_discounts"]["woolworths"]["monthly_discount_pct"] == 0
    assert SECRET not in str(payload)


async def test_update_persists_recalculates_and_pushes_to_every_client(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Saving store options changes totals at once, for all subscribers, and survives reload."""
    entry = await _setup(hass, {CONF_STORE_DISCOUNTS: {"coles": V020_COLES_DISCOUNT}})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.store.upsert_item(_item({COLES: 100.0, ALDI: 90.0}))
    await coordinator.async_update_item("rice", quantity=1)
    assert coordinator.summary.split_total_aud == 90

    watcher = await hass_ws_client(hass)
    await watcher.send_json_auto_id({"type": WS_SUBSCRIBE})
    assert (await watcher.receive_json())["success"]
    await watcher.receive_json()

    editor = await hass_ws_client(hass)
    response = await _call(
        editor,
        {
            "type": WS_UPDATE_STORE_OPTIONS,
            CONF_POSTCODE: "2000",
            CONF_RANKING_MODE: RANKING_PACK_PRICE,
            CONF_STORE_DISCOUNTS: {"coles": {"always_on_discount_pct": 20}},
        },
    )
    assert response["success"], response
    assert response["result"]["summary"]["split_total_aud"] == 80
    pushed = (await watcher.receive_json())["event"]
    assert pushed["summary"]["split_total_aud"] == 80
    assert pushed["ranking_mode"] == RANKING_PACK_PRICE

    # A partial discount update keeps that store's other values and the provider secret.
    saved = entry.options[CONF_STORE_DISCOUNTS]["coles"]
    assert saved == {**V020_COLES_DISCOUNT, "always_on_discount_pct": 20.0}
    assert entry.options[CONF_BYO_TOKEN] == SECRET

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry.entry_id]
    assert reloaded.ranking_mode == RANKING_PACK_PRICE
    assert reloaded.summary.split_total_aud == 80


async def test_disabling_a_store_drops_its_prices_and_manual_choice(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """A store switched off no longer prices or holds items."""
    entry = await _setup(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.store.upsert_item(_item({COLES: 100.0, ALDI: 90.0}))
    await coordinator.async_update_item("rice", selected_store="coles")
    client = await hass_ws_client(hass)

    response = await _call(client, {"type": WS_UPDATE_STORE_OPTIONS, CONF_ENABLED_STORES: ["aldi"]})
    assert response["success"], response
    item = response["result"]["items"][0]
    assert item["selected_store"] == "aldi"
    assert item["manual_store_override"] is False
    assert "coles" not in item["matches"]
    assert response["result"]["provider_health"]["coles"]["status"] == "disabled"
    assert hass.states.get("sensor.au_grocery_split_total").state == "90.0"


@pytest.mark.parametrize(
    ("change", "expected_lookup"),
    [
        ({CONF_POSTCODE: "4000"}, True),
        ({CONF_ENABLED_STORES: ["woolworths", "coles", "aldi"]}, False),
        ({CONF_RANKING_MODE: RANKING_PACK_PRICE}, False),
        ({CONF_STORE_DISCOUNTS: {"aldi": {"always_on_discount_pct": 1}}}, False),
    ],
)
async def test_only_postcode_or_new_stores_trigger_a_lookup(
    hass: HomeAssistant, change: dict[str, Any], expected_lookup: bool
) -> None:
    """Changes that cannot alter search results never spend lookups (or Apify credits)."""
    entry = await _setup(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.store.upsert_item(_item({ALDI: 90.0}))
    lookups: list[str] = []
    coordinator._schedule_debounced_lookup = lookups.append

    await coordinator.async_update_store_options(change)
    assert lookups == (["rice"] if expected_lookup else [])


async def test_a_voucher_added_from_the_card_resets_at_midnight(hass: HomeAssistant) -> None:
    """The reset timer exists even when no voucher was configured at startup."""
    entry = await _setup(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator._unsub_midnight is not None


@pytest.mark.parametrize(
    "bad",
    [
        {CONF_POSTCODE: "20A0"},
        {CONF_POSTCODE: "20000"},
        {CONF_ENABLED_STORES: []},
        {CONF_ENABLED_STORES: ["iga"]},
        {CONF_ENABLED_STORES: ["aldi", "aldi"]},
        {CONF_RANKING_MODE: "cheapest"},
        {CONF_STORE_DISCOUNTS: {"iga": {"always_on_discount_pct": 1}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"always_on_discount_pct": 50.5}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"always_on_discount_pct": 5.25}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"monthly_discount_pct": -1}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"cap_aud": -1}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"min_basket_aud": "nan"}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"min_savings_aud": "inf"}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"reset_day": 0}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"reset_day": 29}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"reset_day": 1.5}}},
        {CONF_STORE_DISCOUNTS: {"coles": {"surprise": 1}}},
        {"byo_token": "overwrite"},
    ],
)
async def test_invalid_updates_are_rejected_without_saving(
    hass: HomeAssistant, hass_ws_client, bad: dict[str, Any]
) -> None:
    """Outside values are validated once, at the WebSocket boundary."""
    entry = await _setup(hass)
    before = dict(entry.options)
    client = await hass_ws_client(hass)
    response = await _call(client, {"type": WS_UPDATE_STORE_OPTIONS, **bad})
    assert response["success"] is False
    assert response["error"]["code"] == "invalid_format"
    assert dict(entry.options) == before


async def test_non_admin_users_cannot_change_store_options(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    """Editing stays admin-only, as it was in the integration settings."""
    entry = await _setup(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    response = await _call(client, {"type": WS_UPDATE_STORE_OPTIONS, CONF_POSTCODE: "3000"})
    assert response["error"]["code"] == "unauthorized"
    assert CONF_POSTCODE not in entry.options
