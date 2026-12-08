"""Persistent storage and bounded LRU price cache for AU Grocery Compare."""

from __future__ import annotations

from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DEFAULT_MAX_CACHE_ENTRIES, DOMAIN, STORAGE_VERSION
from .models import GroceryItem, PinnedMatch, ProductCandidate, RetailerId


class GroceryStore:
    """Wrapper around Home Assistant Store for shopping list, pins, and price cache."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        max_cache_entries: int = DEFAULT_MAX_CACHE_ENTRIES,
    ) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{entry_id}",
        )
        self._max_cache_entries = max(1, max_cache_entries)
        self._items: dict[str, GroceryItem] = {}
        self._pins: dict[str, PinnedMatch] = {}
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._monthly_vouchers: dict[str, dict[str, str]] = {}

    @property
    def items(self) -> list[GroceryItem]:
        """Return all persisted shopping list items in insertion order."""
        return list(self._items.values())

    @property
    def cache_keys(self) -> list[str]:
        """Return current cache keys in LRU order."""
        return list(self._cache.keys())

    async def async_load(self) -> None:
        """Load persisted items, pinned matches, and price cache."""
        raw = await self._store.async_load()
        if not raw or not isinstance(raw, dict):
            return

        self._items = {}
        for item_data in raw.get("items", []):
            item = GroceryItem.from_dict(item_data)
            self._items[item.uid] = item

        self._pins = {}
        for pin_data in raw.get("pins", []):
            pin = PinnedMatch.from_dict(pin_data)
            self._pins[pin.normalized_query] = pin

        self._cache = OrderedDict()
        for key, entry in raw.get("cache", {}).items():
            if isinstance(entry, dict) and "fetched_at" in entry and "candidates" in entry:
                self._cache[key] = entry
        self._evict_if_needed()
        self._monthly_vouchers = raw.get("monthly_vouchers", {})

    async def async_save(self) -> None:
        """Persist items, pinned matches, and bounded price cache."""
        payload = {
            "items": [item.to_dict() for item in self._items.values()],
            "pins": [pin.to_dict() for pin in self._pins.values()],
            "cache": dict(self._cache),
            "monthly_vouchers": {
                store: state.copy() for store, state in self._monthly_vouchers.items()
            },
        }
        await self._store.async_save(payload)

    def monthly_voucher(self, retailer: RetailerId) -> tuple[str | None, str | None]:
        """Return the periods in which a voucher was used and applied for the trip."""
        state = self._monthly_vouchers.get(retailer, {})
        return state.get("used_period"), state.get("applied_for_trip")

    def set_monthly_voucher(
        self, retailer: RetailerId, *, used_period: str | None, applied_for_trip: str | None
    ) -> None:
        """Store the voucher periods, dropping empty retailer entries."""
        state = {
            name: period
            for name, period in (
                ("used_period", used_period),
                ("applied_for_trip", applied_for_trip),
            )
            if period is not None
        }
        if state:
            self._monthly_vouchers[retailer] = state
        else:
            self._monthly_vouchers.pop(retailer, None)

    def get_item(self, uid: str) -> GroceryItem | None:
        """Return an item by UID."""
        return self._items.get(uid)

    def upsert_item(self, item: GroceryItem) -> None:
        """Insert or update an item."""
        self._items[item.uid] = item

    def remove_item(self, uid: str) -> GroceryItem | None:
        """Remove an item by UID."""
        return self._items.pop(uid, None)

    def clear_bought(self, store: RetailerId | None = None) -> int:
        """Remove bought items (optionally filtered to one store) while preserving pins."""
        to_remove: list[str] = []
        for uid, item in self._items.items():
            if not item.bought:
                continue
            if (
                store is None
                or item.bought_store == store
                or (item.bought_store is None and item.selected_store == store)
            ):
                to_remove.append(uid)

        for uid in to_remove:
            self._items.pop(uid, None)
        return len(to_remove)

    def get_pinned(self, normalized_query: str) -> PinnedMatch | None:
        """Return pinned SKU mappings for a normalized query."""
        return self._pins.get(normalized_query)

    def pin_match(
        self,
        normalized_query: str,
        retailer: RetailerId,
        candidate: ProductCandidate,
    ) -> PinnedMatch:
        """Pin a candidate SKU for future lists."""
        pin = self._pins.get(normalized_query)
        if pin is None:
            pin = PinnedMatch(normalized_query=normalized_query)
            self._pins[normalized_query] = pin
        pin.pinned_ids[retailer] = candidate.product_id
        pin.snapshots[retailer] = candidate
        return pin

    def unpin_match(self, normalized_query: str, retailer: RetailerId) -> bool:
        """Remove a pinned SKU for one retailer on a normalized query."""
        pin = self._pins.get(normalized_query)
        if pin is None or retailer not in pin.pinned_ids:
            return False
        pin.pinned_ids.pop(retailer, None)
        pin.snapshots.pop(retailer, None)
        if not pin.pinned_ids:
            self._pins.pop(normalized_query, None)
        return True

    @staticmethod
    def _make_cache_key(retailer: RetailerId, postcode: str, normalized_query: str) -> str:
        return f"{retailer}:{postcode}:{normalized_query}"

    def set_cache(
        self,
        retailer: RetailerId,
        postcode: str,
        normalized_query: str,
        candidates: list[ProductCandidate],
        now: datetime | None = None,
    ) -> None:
        """Store search candidates in bounded LRU cache."""
        key = self._make_cache_key(retailer, postcode, normalized_query)
        timestamp = (now or datetime.now(UTC)).isoformat()
        if key in self._cache:
            self._cache.move_to_end(key)
        self._cache[key] = {
            "fetched_at": timestamp,
            "candidates": [c.to_dict() for c in candidates],
        }
        self._evict_if_needed()

    def get_cache(
        self,
        retailer: RetailerId,
        postcode: str,
        normalized_query: str,
        ttl_hours: int,
        stale_days: int,
        now: datetime | None = None,
    ) -> tuple[list[ProductCandidate] | None, bool]:
        """Look up cached candidates. Returns (candidates, is_stale)."""
        key = self._make_cache_key(retailer, postcode, normalized_query)
        entry = self._cache.get(key)
        if entry is None:
            return None, False

        current_time = now or datetime.now(UTC)
        try:
            fetched_at = datetime.fromisoformat(entry["fetched_at"])
        except (ValueError, KeyError, TypeError):
            self._cache.pop(key, None)
            return None, False

        age = current_time - fetched_at
        if age > timedelta(days=stale_days):
            self._cache.pop(key, None)
            return None, False

        self._cache.move_to_end(key)
        candidates = [ProductCandidate.from_dict(c) for c in entry.get("candidates", [])]
        is_stale = age > timedelta(hours=ttl_hours)
        if is_stale:
            candidates = [c.as_cached() for c in candidates]
        return candidates, is_stale

    def _evict_if_needed(self) -> None:
        """Evict least-recently-used entries beyond max_cache_entries."""
        while len(self._cache) > self._max_cache_entries:
            self._cache.popitem(last=False)
