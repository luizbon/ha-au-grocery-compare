"""Diagnostics support for AU Grocery Compare."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_APIFY_TOKEN, CONF_BYO_TOKEN, CONF_BYO_URL, CONF_POSTCODE, DOMAIN
from .coordinator import GroceryCompareCoordinator

# Secrets and anything that can embed one (endpoint URLs often carry keys) or locate the user.
TO_REDACT = {CONF_APIFY_TOKEN, CONF_BYO_TOKEN, CONF_BYO_URL, CONF_POSTCODE}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    coordinator: GroceryCompareCoordinator | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    return {
        "entry_data": async_redact_data(entry.data, TO_REDACT),
        "entry_options": async_redact_data(entry.options, TO_REDACT),
        "provider_health": (
            {str(r): h.to_dict() for r, h in coordinator.provider_health.items()}
            if coordinator
            else {}
        ),
        "summary": coordinator.summary.to_dict() if coordinator else {},
    }
