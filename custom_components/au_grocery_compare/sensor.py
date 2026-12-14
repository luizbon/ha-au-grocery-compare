"""Sensor entities for AU Grocery Compare."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, RETAILER_LABELS
from .coordinator import GroceryCompareCoordinator
from .models import ALL_RETAILERS, RetailerId


@dataclass(frozen=True, kw_only=True)
class GrocerySensorDescription(SensorEntityDescription):
    """Describes an AU Grocery Compare sensor entity."""

    value_fn: Callable[[GroceryCompareCoordinator], Any]
    attrs_fn: Callable[[GroceryCompareCoordinator], dict[str, Any]] | None = None


def _store_total_attrs(
    coordinator: GroceryCompareCoordinator, retailer: RetailerId
) -> dict[str, Any]:
    bucket = coordinator.summary.by_store_buckets.get(retailer)
    return {
        "matched_items": coordinator.summary.store_matched_counts.get(retailer, 0),
        "total_active_items": coordinator.summary.total_active_items,
        "remaining_in_bucket": bucket.remaining_count if bucket else 0,
        "bought_in_bucket": bucket.bought_count if bucket else 0,
    }


def _provider_status_attrs(coordinator: GroceryCompareCoordinator) -> dict[str, Any]:
    return {
        "postcode": coordinator.postcode,
        "ranking_mode": coordinator.ranking_mode,
        "enabled_stores": [str(s) for s in coordinator.enabled_stores],
        "stores": {str(r): coordinator.provider_health[r].to_dict() for r in ALL_RETAILERS},
    }


def _round_or_none(value: float | None) -> float | None:
    return round(value, 2) if value is not None else None


def _monthly_discount_attrs(coordinator: GroceryCompareCoordinator) -> dict[str, Any]:
    summary = coordinator.summary
    if (retailer := summary.recommended_retailer) is None:
        return {}
    return summary.monthly_opportunities[retailer].sensor_attributes()


SENSOR_DESCRIPTIONS: tuple[GrocerySensorDescription, ...] = (
    GrocerySensorDescription(
        key="split_total",
        name="AU Grocery Split Total",
        native_unit_of_measurement="AUD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:cart-check",
        value_fn=lambda c: _round_or_none(c.summary.split_total_aud),
        attrs_fn=lambda c: {
            "total_active_items": c.summary.total_active_items,
            "unmatched_count": c.summary.unmatched_count,
            "best_single_store": str(c.summary.best_single_store)
            if c.summary.best_single_store
            else None,
        },
    ),
    GrocerySensorDescription(
        key="woolworths_total",
        name="AU Grocery Woolworths Total",
        native_unit_of_measurement="AUD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:store",
        value_fn=lambda c: _round_or_none(c.summary.store_totals_aud.get(RetailerId.WOOLWORTHS)),
        attrs_fn=lambda c: _store_total_attrs(c, RetailerId.WOOLWORTHS),
    ),
    GrocerySensorDescription(
        key="coles_total",
        name="AU Grocery Coles Total",
        native_unit_of_measurement="AUD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:store",
        value_fn=lambda c: _round_or_none(c.summary.store_totals_aud.get(RetailerId.COLES)),
        attrs_fn=lambda c: _store_total_attrs(c, RetailerId.COLES),
    ),
    GrocerySensorDescription(
        key="aldi_total",
        name="AU Grocery ALDI Total",
        native_unit_of_measurement="AUD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:store",
        value_fn=lambda c: _round_or_none(c.summary.store_totals_aud.get(RetailerId.ALDI)),
        attrs_fn=lambda c: _store_total_attrs(c, RetailerId.ALDI),
    ),
    GrocerySensorDescription(
        key="amazon_total",
        name="AU Grocery Amazon AU Total",
        native_unit_of_measurement="AUD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:store",
        value_fn=lambda c: _round_or_none(c.summary.store_totals_aud.get(RetailerId.AMAZON)),
        attrs_fn=lambda c: _store_total_attrs(c, RetailerId.AMAZON),
    ),
    GrocerySensorDescription(
        key="potential_savings",
        name="AU Grocery Potential Savings",
        native_unit_of_measurement="AUD",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:piggy-bank-outline",
        value_fn=lambda c: _round_or_none(c.summary.potential_savings_aud),
        attrs_fn=lambda c: {
            "best_single_store": str(c.summary.best_single_store)
            if c.summary.best_single_store
            else None,
            "best_single_store_complete": c.summary.best_single_store_complete,
        },
    ),
    GrocerySensorDescription(
        key="monthly_discount_opportunity",
        name="AU Grocery Monthly Discount Opportunity",
        device_class=SensorDeviceClass.ENUM,
        options=["none", *(str(retailer) for retailer in ALL_RETAILERS)],
        icon="mdi:ticket-percent-outline",
        value_fn=lambda c: c.summary.recommended_retailer or "none",
        attrs_fn=_monthly_discount_attrs,
    ),
    GrocerySensorDescription(
        key="deals_on_now",
        name="AU Grocery Deals On Now",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:tag-heart-outline",
        value_fn=lambda c: sum(1 for w in c.store.watches if c.store.watch_state(w.watch_id).deal),
        attrs_fn=lambda c: {
            "watched_products": len(c.store.watches),
            "runs_this_month": c.monitor.runs_used,
            "monthly_run_cap": c.monitor.run_cap,
            "last_checked": c.monitor.last_check,
        },
    ),
    GrocerySensorDescription(
        key="provider_status",
        name="AU Grocery Provider Status",
        device_class=SensorDeviceClass.ENUM,
        options=["ok", "degraded", "cached", "unchecked"],
        icon="mdi:cloud-check-outline",
        value_fn=lambda c: c.overall_provider_status,
        attrs_fn=_provider_status_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up AU Grocery Compare sensor entities."""
    coordinator: GroceryCompareCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        AuGrocerySensorEntity(coordinator, description) for description in SENSOR_DESCRIPTIONS
    )

    known: set[str] = set()

    @callback
    def _add_watch_sensors() -> None:
        fresh = [w for w in coordinator.store.watches if w.watch_id not in known]
        known.update(w.watch_id for w in fresh)
        async_add_entities(AuGroceryWatchSensor(coordinator, w.watch_id) for w in fresh)

    _add_watch_sensors()
    entry.async_on_unload(coordinator.async_add_listener(_add_watch_sensors))


class AuGrocerySensorEntity(CoordinatorEntity[GroceryCompareCoordinator], SensorEntity):
    """Sensor exposing AU Grocery Compare basket totals or provider health."""

    entity_description: GrocerySensorDescription

    def __init__(
        self,
        coordinator: GroceryCompareCoordinator,
        description: GrocerySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"

    @property
    def native_value(self) -> Any:
        """Return current sensor value."""
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return compact entity attributes without bloated candidate JSON."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator)


WATCH_STATES = ["on_deal", "regular", "unknown"]


class AuGroceryWatchSensor(CoordinatorEntity[GroceryCompareCoordinator], SensorEntity):
    """One watched product: on deal, price, saving, store and when the deal ends."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = WATCH_STATES
    _attr_icon = "mdi:tag-heart-outline"

    def __init__(self, coordinator: GroceryCompareCoordinator, watch_id: str) -> None:
        super().__init__(coordinator)
        self._watch_id = watch_id
        self._attr_unique_id = f"{coordinator.entry.entry_id}_watch_{watch_id}"
        if (watch := coordinator.store.get_watch(watch_id)) is not None:
            self._attr_name = (
                f"AU Grocery Watch {watch.name} {RETAILER_LABELS[str(watch.retailer)]}"
            )

    @property
    def available(self) -> bool:
        """The sensor goes away with its watch."""
        return self.coordinator.store.get_watch(self._watch_id) is not None

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.store.get_watch(self._watch_id) is None:
            registry = er.async_get(self.hass)
            if self.entity_id and registry.async_get(self.entity_id):
                registry.async_remove(self.entity_id)
            return
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> str:
        """Deal status."""
        state = self.coordinator.store.watch_state(self._watch_id)
        if state.deal is not None:
            return "on_deal"
        return "regular" if state.candidate is not None else "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Price, saving, store and deal end date."""
        watch = self.coordinator.store.get_watch(self._watch_id)
        state = self.coordinator.store.watch_state(self._watch_id)
        candidate = state.candidate
        deal = state.deal.to_dict() if state.deal else {}
        regular_price = candidate.price_aud if candidate else None
        return {
            "store": str(watch.retailer) if watch else None,
            "product": candidate.name if candidate else (watch.name if watch else None),
            "price": deal.get("price_aud", regular_price),
            "was_price": deal.get("was_price_aud"),
            "saving": deal.get("saving_aud"),
            "percent_off": deal.get("percent_off"),
            "deal_type": deal.get("kind"),
            "deal_ends": deal.get("ends_at"),
            "last_checked": state.checked_at or None,
        }
