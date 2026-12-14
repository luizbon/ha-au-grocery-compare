"""WebSocket API for AU Grocery Compare custom Lovelace card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .const import (
    DOMAIN,
    SUGGESTION_DEFAULT_LIMIT,
    SUGGESTION_MAX_LIMIT,
    SUGGESTION_MIN_QUERY_LENGTH,
    WS_ADD_ITEM,
    WS_ADD_WATCH,
    WS_CHECK_DEALS,
    WS_CLEAR_BOUGHT,
    WS_MARK_MONTHLY_DISCOUNT_USED,
    WS_REFRESH,
    WS_REMOVE_ITEM,
    WS_REMOVE_WATCH,
    WS_SEARCH_SUGGESTIONS,
    WS_SELECT_CANDIDATE,
    WS_SET_MONTHLY_DISCOUNT_TRIP,
    WS_SUBSCRIBE,
    WS_TOGGLE_BOUGHT,
    WS_UNPIN_MATCH,
    WS_UPDATE_ITEM,
    WS_UPDATE_STORE_OPTIONS,
)
from .coordinator import GroceryCompareCoordinator
from .models import ALL_RETAILERS
from .store_options import STORE_OPTIONS_FIELDS

_RETAILER_VALUES = vol.In([str(r) for r in ALL_RETAILERS])


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None = None
) -> GroceryCompareCoordinator | None:
    entries: dict[str, GroceryCompareCoordinator] = hass.data.get(DOMAIN, {})
    if not entries:
        return None
    if entry_id:
        return entries.get(entry_id)
    return next(iter(entries.values()))


def _coordinator_or_error(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> GroceryCompareCoordinator | None:
    """Return the targeted coordinator, answering the client when there is none."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
    return coordinator


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all AU Grocery Compare WebSocket commands once."""
    if hass.data.get(f"{DOMAIN}_ws_registered"):
        return
    hass.data[f"{DOMAIN}_ws_registered"] = True

    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_add_item)
    websocket_api.async_register_command(hass, ws_update_item)
    websocket_api.async_register_command(hass, ws_toggle_bought)
    websocket_api.async_register_command(hass, ws_remove_item)
    websocket_api.async_register_command(hass, ws_clear_bought)
    websocket_api.async_register_command(hass, ws_select_candidate)
    websocket_api.async_register_command(hass, ws_unpin_match)
    websocket_api.async_register_command(hass, ws_refresh)
    websocket_api.async_register_command(hass, ws_set_monthly_discount_trip)
    websocket_api.async_register_command(hass, ws_mark_monthly_discount_used)
    websocket_api.async_register_command(hass, ws_update_store_options)
    websocket_api.async_register_command(hass, ws_search_suggestions)
    websocket_api.async_register_command(hass, ws_add_watch)
    websocket_api.async_register_command(hass, ws_remove_watch)
    websocket_api.async_register_command(hass, ws_check_deals)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SUBSCRIBE,
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Subscribe to live AU Grocery Compare state pushes."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return

    @callback
    def _send_update(payload: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], payload))

    unsub = coordinator.add_ws_listener(_send_update)
    connection.subscriptions[msg["id"]] = unsub
    connection.send_result(msg["id"])
    _send_update(coordinator.get_frontend_payload())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_ITEM,
        vol.Required("name"): str,
        vol.Optional("quantity", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
        vol.Optional("search_query"): str,
        vol.Optional("suggestion"): {
            vol.Required("retailer"): _RETAILER_VALUES,
            vol.Required("product_id"): str,
        },
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_add_item(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add an item to the shopping list."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    try:
        picked = msg.get("suggestion")
        item = await coordinator.async_add_item(
            msg["name"],
            quantity=msg["quantity"],
            suggestion=(picked["retailer"], picked["product_id"]) if picked else None,
            search_query=msg.get("search_query"),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"uid": item.uid, "item": coordinator.serialize_item(item)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_ITEM,
        vol.Required("uid"): str,
        vol.Optional("name"): str,
        vol.Optional("quantity"): vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
        vol.Optional("selected_store"): vol.Any(None, "", _RETAILER_VALUES),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_update_item(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update item name, quantity, or store override."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return

    clear_override = "selected_store" in msg and msg["selected_store"] in (None, "")
    try:
        item = await coordinator.async_update_item(
            msg["uid"],
            name=msg.get("name"),
            quantity=msg.get("quantity"),
            selected_store=msg.get("selected_store") if not clear_override else None,
            clear_store_override=clear_override,
        )
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    connection.send_result(msg["id"], {"item": coordinator.serialize_item(item)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TOGGLE_BOUGHT,
        vol.Required("uid"): str,
        vol.Required("bought"): bool,
        vol.Optional("bought_store"): vol.Any(None, _RETAILER_VALUES),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_toggle_bought(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Toggle bought/unbought state on an item."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    try:
        item = await coordinator.async_toggle_bought(
            msg["uid"],
            bought=msg["bought"],
            bought_store=msg.get("bought_store"),
        )
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    connection.send_result(msg["id"], {"item": coordinator.serialize_item(item)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_ITEM,
        vol.Required("uid"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_remove_item(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove an item from the shopping list."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    removed = await coordinator.async_remove_item(msg["uid"])
    connection.send_result(msg["id"], {"removed": removed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CLEAR_BOUGHT,
        vol.Optional("store"): vol.Any(None, _RETAILER_VALUES),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_clear_bought(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clear bought items (optionally for one store) while preserving pinned SKUs."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    removed = await coordinator.async_clear_bought(msg.get("store"))
    connection.send_result(msg["id"], {"removed": removed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SELECT_CANDIDATE,
        vol.Required("uid"): str,
        vol.Required("retailer"): _RETAILER_VALUES,
        vol.Required("product_id"): str,
        vol.Optional("pin", default=False): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_select_candidate(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Select an alternative candidate for this trip and optionally pin permanently."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    try:
        item = await coordinator.async_select_candidate(
            msg["uid"],
            msg["retailer"],
            msg["product_id"],
            pin=msg["pin"],
        )
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    connection.send_result(msg["id"], {"item": coordinator.serialize_item(item)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UNPIN_MATCH,
        vol.Required("normalized_query"): str,
        vol.Required("retailer"): _RETAILER_VALUES,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_unpin_match(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove a pinned SKU for a normalized query and retailer."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    removed = await coordinator.async_unpin_match(msg["normalized_query"], msg["retailer"])
    connection.send_result(msg["id"], {"unpinned": removed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REFRESH,
        vol.Optional("uid"): str,
        vol.Optional("force", default=False): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_refresh(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Refresh prices for one item or the entire active list."""
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    await coordinator.async_refresh_prices(uid=msg.get("uid"), force=msg["force"])
    connection.send_result(msg["id"], coordinator.get_frontend_payload())


async def _async_update_monthly_voucher(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    *,
    apply: bool | None = None,
    used: bool | None = None,
) -> None:
    coordinator = _resolve_coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "AU Grocery Compare is not configured")
        return
    try:
        await coordinator.async_set_monthly_voucher(msg["retailer"], apply=apply, used=used)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "invalid_voucher", str(err))
        return
    connection.send_result(msg["id"], coordinator.get_frontend_payload())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SET_MONTHLY_DISCOUNT_TRIP,
        vol.Required("retailer"): _RETAILER_VALUES,
        vol.Required("apply"): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_set_monthly_discount_trip(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Set whether a voucher is included in current trip estimates."""
    await _async_update_monthly_voucher(hass, connection, msg, apply=msg["apply"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_MARK_MONTHLY_DISCOUNT_USED,
        vol.Required("retailer"): _RETAILER_VALUES,
        vol.Required("used"): bool,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_mark_monthly_discount_used(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Record or undo voucher use for the current reset period."""
    await _async_update_monthly_voucher(hass, connection, msg, used=msg["used"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_STORE_OPTIONS,
        vol.Optional("entry_id"): str,
        **STORE_OPTIONS_FIELDS,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_store_options(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save the store options edited from the card."""
    if (coordinator := _coordinator_or_error(hass, connection, msg)) is None:
        return
    changes = {key: msg[key] for key in map(str, STORE_OPTIONS_FIELDS) if key in msg}
    await coordinator.async_update_store_options(changes)
    connection.send_result(msg["id"], coordinator.get_frontend_payload())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SEARCH_SUGGESTIONS,
        vol.Required("query"): vol.All(
            str, vol.Strip, vol.Length(min=SUGGESTION_MIN_QUERY_LENGTH, max=100)
        ),
        vol.Optional("limit", default=SUGGESTION_DEFAULT_LIMIT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=SUGGESTION_MAX_LIMIT)
        ),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_search_suggestions(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Suggest products for a partial query from native direct stores."""
    if (coordinator := _coordinator_or_error(hass, connection, msg)) is None:
        return
    connection.send_result(
        msg["id"], await coordinator.suggestions.async_search(msg["query"], msg["limit"])
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_WATCH,
        vol.Required("retailer"): _RETAILER_VALUES,
        vol.Required("name"): vol.All(str, vol.Strip, vol.Length(min=1, max=120)),
        vol.Optional("product_id"): str,
        vol.Optional("query"): vol.All(str, vol.Strip, vol.Length(min=1, max=120)),
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_add_watch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Watch a product or search term at one store."""
    if (coordinator := _coordinator_or_error(hass, connection, msg)) is None:
        return
    watch = await coordinator.async_add_watch(
        msg["retailer"], msg["name"], product_id=msg.get("product_id"), query=msg.get("query")
    )
    connection.send_result(msg["id"], {"watch": coordinator.serialize_watch(watch)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_WATCH,
        vol.Required("watch_id"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_remove_watch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Stop watching a product."""
    if (coordinator := _coordinator_or_error(hass, connection, msg)) is None:
        return
    removed = await coordinator.async_remove_watch(msg["watch_id"])
    connection.send_result(msg["id"], {"removed": removed})


@websocket_api.websocket_command(
    {vol.Required("type"): WS_CHECK_DEALS, vol.Optional("entry_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_check_deals(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Run the price and deal check now (still bound by the monthly run cap)."""
    if (coordinator := _coordinator_or_error(hass, connection, msg)) is None:
        return
    await coordinator.monitor.async_check()
    connection.send_result(msg["id"], coordinator.get_frontend_payload())
