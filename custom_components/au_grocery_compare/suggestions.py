"""Lookup-as-you-type product suggestions from retailers with native direct search.

Only direct providers that declare ``supports_native_search`` are queried, so typing never
runs Apify or a Custom REST endpoint.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .const import (
    SUGGESTION_COOLDOWN_SECONDS,
    SUGGESTION_MAX_CACHE_ENTRIES,
    SUGGESTION_TIMEOUT_SECONDS,
)
from .matcher import format_unit_price_display, normalize_query, rank_suggestions
from .models import ProductCandidate, RetailerId

if TYPE_CHECKING:
    from .coordinator import GroceryCompareCoordinator

_LOGGER = logging.getLogger(__name__)


def _remember(cache: OrderedDict, key: Any, value: Any) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > SUGGESTION_MAX_CACHE_ENTRIES:
        cache.popitem(last=False)


def _payload(candidate: ProductCandidate) -> dict[str, Any]:
    unit_display = candidate.unit_price_display
    if (
        candidate.applied_discount_pct
        and candidate.effective_unit_price_aud is not None
        and candidate.unit_measure
    ):
        unit_display = format_unit_price_display(
            candidate.effective_unit_price_aud, candidate.unit_measure
        )
    return {
        "retailer": str(candidate.retailer),
        "product_id": candidate.product_id,
        "name": " ".join(candidate.name.split()),
        "brand": candidate.brand,
        "pack_size_text": candidate.pack_size_text,
        "price_aud": round(candidate.price_aud, 2),
        "effective_price_aud": round(candidate.effective_price_aud, 2),
        "unit_price_display": unit_display,
        "on_special": candidate.on_special,
        "image_url": candidate.image_url,
    }


class SuggestionSearch:
    """Search native stores for a partial query, keeping results in memory only."""

    def __init__(self, coordinator: GroceryCompareCoordinator) -> None:
        self._coordinator = coordinator
        self._cache: OrderedDict[
            tuple[RetailerId, str], tuple[datetime, list[ProductCandidate]]
        ] = OrderedDict()
        self._offered: OrderedDict[tuple[RetailerId, str], ProductCandidate] = OrderedDict()
        self._cooldown_until: dict[RetailerId, datetime] = {}

    def offered(self, retailer: RetailerId, product_id: str) -> ProductCandidate | None:
        """Return a product previously sent to a card, so clients never supply prices."""
        return self._offered.get((retailer, product_id))

    def offer(self, candidate: ProductCandidate) -> None:
        """Make a product the card can add to the list (a watched deal)."""
        _remember(self._offered, (candidate.retailer, candidate.product_id), candidate)

    def get_fresh_candidates(
        self, store: RetailerId, normalized: str
    ) -> list[ProductCandidate] | None:
        """Return unexpired in-memory suggestion results so add-item avoids duplicate fetches."""
        remembered = self._cache.get((store, normalized))
        if not remembered:
            return None
        fetched_at, candidates = remembered
        ttl = timedelta(hours=self._coordinator.cache_ttl_hours)
        if datetime.now(UTC) - fetched_at > ttl:
            return None
        return list(candidates)

    async def async_search(self, query: str, limit: int) -> dict[str, Any]:
        """Return ranked suggestions plus the native stores that could not answer."""
        query = query.strip()
        coordinator = self._coordinator
        providers = {
            store: provider
            for store in coordinator.enabled_stores
            if (provider := coordinator.build_direct_provider(store)).supports_native_search
        }
        results = await asyncio.gather(
            *(self._async_candidates(provider, query, limit) for provider in providers.values())
        )

        discounts = coordinator.store_discounts
        candidates: list[ProductCandidate] = []
        unavailable: list[str] = []
        for store, found in zip(providers, results, strict=True):
            if found is None:
                unavailable.append(str(store))
                continue
            discount = discounts.get(store)
            pct = discount.always_on_discount_pct if discount else 0.0
            candidates.extend(candidate.with_discount(pct) for candidate in found)

        ranked = rank_suggestions(query, candidates, coordinator.ranking_mode, limit)
        for candidate in ranked:
            _remember(self._offered, (candidate.retailer, candidate.product_id), candidate)
        return {
            "query": query,
            "suggestions": [_payload(candidate) for candidate in ranked],
            "unavailable": unavailable,
        }

    async def _async_candidates(
        self, provider: Any, query: str, limit: int
    ) -> list[ProductCandidate] | None:
        """Return one store's products from cache or a live search; None when unavailable."""
        key = (provider.retailer, normalize_query(query))
        cached = self._cached(*key)
        if cached is not None:
            return cached
        found = await self._async_live(provider, query, limit)
        if found is not None:
            _remember(self._cache, key, (datetime.now(UTC), found))
        return found

    def _cached(self, store: RetailerId, normalized: str) -> list[ProductCandidate] | None:
        """Look in the typeahead memory, then in fresh list-item lookups."""
        coordinator = self._coordinator
        remembered = self._cache.get((store, normalized))
        ttl = timedelta(hours=coordinator.cache_ttl_hours)
        if remembered and datetime.now(UTC) - remembered[0] <= ttl:
            return remembered[1]
        stored, is_stale = coordinator.store.get_cache(
            store,
            coordinator.postcode,
            normalized,
            ttl_hours=coordinator.cache_ttl_hours,
            stale_days=coordinator.stale_fallback_days,
        )
        return None if is_stale else stored

    async def _async_live(
        self, provider: Any, query: str, limit: int
    ) -> list[ProductCandidate] | None:
        """Search a retailer once, backing off for a while after it blocks us."""
        store: RetailerId = provider.retailer
        now = datetime.now(UTC)
        if now < self._cooldown_until.get(store, now):
            return None
        try:
            async with asyncio.timeout(SUGGESTION_TIMEOUT_SECONDS):
                result = await provider.search(query, self._coordinator.postcode, limit)
        except TimeoutError:
            return None
        except Exception as err:  # one retailer's bad payload must not hide the others
            _LOGGER.warning("Suggestion search for %s raised %s", store, type(err).__name__)
            return None
        if result.status == "ok":
            return result.candidates
        if result.status in {"blocked", "rate_limited"}:
            self._cooldown_until[store] = now + timedelta(seconds=SUGGESTION_COOLDOWN_SECONDS)
        return None
