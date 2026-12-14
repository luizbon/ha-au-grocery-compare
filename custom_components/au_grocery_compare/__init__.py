"""AU Grocery Compare custom integration for Home Assistant."""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError

from .const import (
    CONF_APIFY_TOKEN,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONFIG_ENTRY_VERSION,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
    EXTERNAL_MODE_DISABLED,
    FRONTEND_BASE_URL,
    FRONTEND_CARD_RESOURCE_URL,
    FRONTEND_CARD_URL,
    PLATFORMS,
    SERVICE_CHECK_DEALS,
    SERVICE_CLEAR_BOUGHT,
    SERVICE_MARK_MONTHLY_DISCOUNT_USED,
    SERVICE_PIN_PRODUCT,
    SERVICE_REFRESH_PRICES,
)
from .coordinator import GroceryCompareCoordinator
from .models import ALL_RETAILERS
from .websocket_api import async_register_websocket_commands

_LOGGER = logging.getLogger(__name__)

_RETAILER_SCHEMA = vol.In([str(r) for r in ALL_RETAILERS])


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Register static path for the bundled Lovelace card and add Lovelace resource."""
    if hass.data.get(f"{DOMAIN}_frontend_registered"):
        return

    frontend_dir = Path(__file__).parent / "frontend"
    if hass.http is not None and frontend_dir.exists():
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    FRONTEND_BASE_URL,
                    str(frontend_dir),
                    cache_headers=False,
                )
            ]
        )

    await _async_register_lovelace_resource(hass)
    hass.data[f"{DOMAIN}_frontend_registered"] = True


async def _async_register_lovelace_resource(hass: HomeAssistant) -> None:
    """Auto-register the bundled card as a Lovelace module resource when in storage mode."""
    lovelace = hass.data.get("lovelace")
    if lovelace is None:
        return

    # Support both HA 2025+ LovelaceData object and legacy dict form
    resources = getattr(lovelace, "resources", None)
    mode = getattr(lovelace, "resource_mode", None) or getattr(lovelace, "mode", None)
    if resources is None and isinstance(lovelace, dict):
        resources = lovelace.get("resources")
        mode = lovelace.get("mode")

    if mode != "storage" or resources is None:
        return

    try:
        if hasattr(resources, "loaded") and not resources.loaded:
            await resources.async_load()
        existing_items = resources.async_items() if hasattr(resources, "async_items") else []
        for item in existing_items:
            url = str(item.get("url", ""))
            if url.startswith(FRONTEND_CARD_URL):
                if url != FRONTEND_CARD_RESOURCE_URL and hasattr(resources, "async_update_item"):
                    await resources.async_update_item(
                        item["id"],
                        {"res_type": "module", "url": FRONTEND_CARD_RESOURCE_URL},
                    )
                return

        if hasattr(resources, "async_create_item"):
            await resources.async_create_item(
                {"res_type": "module", "url": FRONTEND_CARD_RESOURCE_URL}
            )
    except Exception:  # pragma: no cover - defensive around HA internal lovelace API drift
        _LOGGER.debug("Skipping automatic Lovelace resource registration", exc_info=True)


def _iter_coordinators(
    hass: HomeAssistant, entry_id: str | None = None
) -> list[GroceryCompareCoordinator]:
    entries: dict[str, GroceryCompareCoordinator] = hass.data.get(DOMAIN, {})
    if entry_id and entry_id in entries:
        return [entries[entry_id]]
    return list(entries.values())


def _async_register_services(hass: HomeAssistant) -> None:
    """Register domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_REFRESH_PRICES):
        return

    async def handle_refresh_prices(call: ServiceCall) -> None:
        force = bool(call.data.get("force", False))
        entry_id = call.data.get("entry_id")
        for coordinator in _iter_coordinators(hass, entry_id):
            await coordinator.async_refresh_prices(force=force)

    async def handle_clear_bought(call: ServiceCall) -> None:
        store = call.data.get("store")
        entry_id = call.data.get("entry_id")
        for coordinator in _iter_coordinators(hass, entry_id):
            await coordinator.async_clear_bought(store=store)

    async def handle_pin_product(call: ServiceCall) -> None:
        query = str(call.data["query"])
        retailer = str(call.data["retailer"])
        product_id = str(call.data["product_id"])
        entry_id = call.data.get("entry_id")
        for coordinator in _iter_coordinators(hass, entry_id):
            await coordinator.async_pin_product_by_query(query, retailer, product_id)

    async def handle_monthly_discount_used(call: ServiceCall) -> None:
        entries: dict[str, GroceryCompareCoordinator] = hass.data.get(DOMAIN, {})
        retailer = call.data["retailer"]
        entry_id = call.data.get("entry_id")
        targets = [
            coordinator
            for key, coordinator in entries.items()
            if (entry_id is None or entry_id == key)
            and retailer in coordinator.summary.monthly_opportunities
        ]
        if not targets:
            raise ServiceValidationError("No matching list has a voucher configured for this store")
        for coordinator in targets:
            await coordinator.async_set_monthly_voucher(retailer, used=call.data["used"])

    async def handle_check_deals(call: ServiceCall) -> None:
        for coordinator in _iter_coordinators(hass, call.data.get("entry_id")):
            await coordinator.monitor.async_check()

    hass.services.async_register(
        DOMAIN,
        SERVICE_CHECK_DEALS,
        handle_check_deals,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH_PRICES,
        handle_refresh_prices,
        schema=vol.Schema(
            {
                vol.Optional("force", default=False): bool,
                vol.Optional("entry_id"): str,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR_BOUGHT,
        handle_clear_bought,
        schema=vol.Schema(
            {
                vol.Optional("store"): _RETAILER_SCHEMA,
                vol.Optional("entry_id"): str,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PIN_PRODUCT,
        handle_pin_product,
        schema=vol.Schema(
            {
                vol.Required("query"): str,
                vol.Required("retailer"): _RETAILER_SCHEMA,
                vol.Required("product_id"): str,
                vol.Optional("entry_id"): str,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_MARK_MONTHLY_DISCOUNT_USED,
        handle_monthly_discount_used,
        schema=vol.Schema(
            {
                vol.Required("retailer"): _RETAILER_SCHEMA,
                vol.Optional("used", default=True): bool,
                vol.Optional("entry_id"): str,
            }
        ),
    )


def _selected_service(entry: ConfigEntry) -> str:
    """The external service a pre-v2 entry was using: apify, custom_rest or disabled."""
    options = {**entry.data, **entry.options}
    mode = options.get(CONF_EXTERNAL_PROVIDER_MODE)
    if mode in (EXTERNAL_MODE_APIFY, EXTERNAL_MODE_CUSTOM_REST):
        return str(mode)
    if (
        mode is None
        and options.get(CONF_BYO_ENABLED)
        and str(options.get(CONF_BYO_URL, "")).strip()
    ):
        return EXTERNAL_MODE_CUSTOM_REST
    if "amazon" in (options.get(CONF_ENABLED_STORES) or []):
        return EXTERNAL_MODE_APIFY  # Amazon AU always used the shared token via Apify
    return EXTERNAL_MODE_DISABLED


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Split the single shared token option into one option per service (v1 -> v2)."""
    if entry.version > CONFIG_ENTRY_VERSION:
        return False
    if entry.version == 1:
        options = dict(entry.options)
        token = str(options.pop(CONF_BYO_TOKEN, "") or "").strip()
        service = _selected_service(entry)
        if token and service == EXTERNAL_MODE_APIFY:
            options[CONF_APIFY_TOKEN] = token
        elif token and service == EXTERNAL_MODE_CUSTOM_REST:
            options[CONF_BYO_TOKEN] = token
        # With no external service selected the token has no safe destination and is dropped.
        hass.config_entries.async_update_entry(entry, options=options, version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up AU Grocery Compare from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    coordinator = GroceryCompareCoordinator(hass, entry)
    await coordinator.async_initialize()
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await _async_register_frontend(hass)
    async_register_websocket_commands(hass)
    _async_register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an AU Grocery Compare config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: GroceryCompareCoordinator | None = hass.data.get(DOMAIN, {}).pop(
            entry.entry_id, None
        )
        if coordinator is not None:
            await coordinator.async_shutdown_cleanup()
        if not hass.data.get(DOMAIN):
            for svc in (
                SERVICE_CHECK_DEALS,
                SERVICE_REFRESH_PRICES,
                SERVICE_CLEAR_BOUGHT,
                SERVICE_PIN_PRODUCT,
                SERVICE_MARK_MONTHLY_DISCOUNT_USED,
            ):
                if hass.services.has_service(DOMAIN, svc):
                    hass.services.async_remove(DOMAIN, svc)
    return unload_ok
