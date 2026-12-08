"""Coordinator for AU Grocery Compare."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    BYO_MODE_FALLBACK,
    BYO_MODE_NONE,
    BYO_MODE_OVERRIDE,
    CONF_APIFY_ACTOR_ID,
    CONF_BYO_ALDI_MODE,
    CONF_BYO_COLES_MODE,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_BYO_WOOLWORTHS_MODE,
    CONF_CACHE_TTL_HOURS,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_EXTERNAL_TIMEOUT_SECONDS,
    CONF_LIST_NAME,
    CONF_MAX_CANDIDATES,
    CONF_POSTCODE,
    CONF_RANKING_MODE,
    CONF_STALE_FALLBACK_DAYS,
    CONF_STORE_DISCOUNTS,
    CONF_THROTTLE_SECONDS,
    DEFAULT_APIFY_ACTOR_ID,
    DEFAULT_CACHE_TTL_HOURS,
    DEFAULT_DEBOUNCE_SECONDS,
    DEFAULT_ENABLED_STORES,
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    DEFAULT_LIST_NAME,
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_POSTCODE,
    DEFAULT_RANKING_MODE,
    DEFAULT_STALE_FALLBACK_DAYS,
    DEFAULT_THROTTLE_SECONDS,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
    EXTERNAL_MODE_DISABLED,
    ROUTING_ALL_ENABLED,
    ROUTING_BLOCKED_FALLBACK,
    ROUTING_WOOLWORTHS_ONLY,
)
from .matcher import normalize_query, rank_candidates
from .models import (
    ALL_RETAILERS,
    BasketSummary,
    GroceryItem,
    MonthlyVoucher,
    ProductCandidate,
    ProviderHealth,
    RetailerId,
    StoreDiscount,
    monthly_period,
)
from .optimizer import optimize_basket
from .providers import (
    AldiProvider,
    ApifyProvider,
    ByoRestProvider,
    ColesProvider,
    PriceProvider,
    ProviderResult,
    RetailerThrottler,
    WoolworthsProvider,
)
from .storage import GroceryStore
from .suggestions import SuggestionSearch

_LOGGER = logging.getLogger(__name__)


_DEFAULT_PRICING_SCOPE: dict[RetailerId, str] = {
    RetailerId.WOOLWORTHS: "postcode",
    RetailerId.COLES: "national",
    RetailerId.ALDI: "national",
}


class GroceryCompareCoordinator(DataUpdateCoordinator[BasketSummary]):
    """Coordinates shopping list state, debounced lookups, caching, and basket optimization."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.store = GroceryStore(hass, entry.entry_id)
        self.suggestions = SuggestionSearch(self)
        self.summary = BasketSummary()
        self.provider_health: dict[RetailerId, ProviderHealth] = {
            r: ProviderHealth(
                retailer=r,
                status="ok",
                pricing_scope=_DEFAULT_PRICING_SCOPE[r],
            )
            for r in ALL_RETAILERS
        }
        self._ws_listeners: list[Callable[[dict[str, Any]], None]] = []
        self._debounce_handle: asyncio.TimerHandle | None = None
        self._pending_lookup_uids: set[str] = set()
        self._lookup_lock = asyncio.Lock()
        self._voucher_lock = asyncio.Lock()
        self._unsub_midnight: Callable[[], None] | None = None

        self._throttlers: dict[RetailerId, RetailerThrottler] = {}
        self._rebuild_throttlers()

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(hours=max(1, self.cache_ttl_hours)),
        )

    def _get_opt(self, key: str, default: Any) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        if key in self.entry.data:
            return self.entry.data[key]
        return default

    @property
    def list_name(self) -> str:
        """Configured shopping list display name."""
        return str(self._get_opt(CONF_LIST_NAME, self.entry.title or DEFAULT_LIST_NAME))

    @property
    def postcode(self) -> str:
        """Configured 4-digit Australian postcode."""
        return str(self._get_opt(CONF_POSTCODE, DEFAULT_POSTCODE))

    @property
    def enabled_stores(self) -> list[RetailerId]:
        """Configured enabled supermarket chains."""
        raw = self._get_opt(CONF_ENABLED_STORES, DEFAULT_ENABLED_STORES)
        stores: list[RetailerId] = []
        for val in raw:
            try:
                retailer = RetailerId(val)
            except ValueError:
                continue
            if retailer not in stores:
                stores.append(retailer)
        return stores or [RetailerId.WOOLWORTHS, RetailerId.COLES, RetailerId.ALDI]

    @property
    def ranking_mode(self) -> str:
        """Configured comparison metric ('unit_price' or 'pack_price')."""
        return str(self._get_opt(CONF_RANKING_MODE, DEFAULT_RANKING_MODE))

    def _configured_discount(self, retailer: RetailerId) -> StoreDiscount:
        configured = self.entry.options.get(CONF_STORE_DISCOUNTS, {})
        return StoreDiscount(**configured.get(retailer, {}))

    @property
    def store_discounts(self) -> dict[RetailerId, StoreDiscount]:
        """Return discount options, with discounts disabled for older entries."""
        configured = self.entry.options.get(CONF_STORE_DISCOUNTS, {})
        return {
            retailer: self._configured_discount(retailer)
            for retailer in self.enabled_stores
            if retailer in configured
        }

    @property
    def cache_ttl_hours(self) -> int:
        """Configured cache TTL in hours."""
        return max(1, int(self._get_opt(CONF_CACHE_TTL_HOURS, DEFAULT_CACHE_TTL_HOURS)))

    @property
    def stale_fallback_days(self) -> int:
        """Configured stale cache fallback window in days."""
        return max(1, int(self._get_opt(CONF_STALE_FALLBACK_DAYS, DEFAULT_STALE_FALLBACK_DAYS)))

    @property
    def max_candidates(self) -> int:
        """Configured maximum candidates retained per store."""
        return max(1, int(self._get_opt(CONF_MAX_CANDIDATES, DEFAULT_MAX_CANDIDATES)))

    @property
    def throttle_seconds(self) -> float:
        """Configured polite per-retailer minimum request interval."""
        return max(0.0, float(self._get_opt(CONF_THROTTLE_SECONDS, DEFAULT_THROTTLE_SECONDS)))

    @property
    def external_provider_mode(self) -> str:
        """Return active external provider mode ('disabled', 'apify', or 'custom_rest')."""
        explicit = self._get_opt(CONF_EXTERNAL_PROVIDER_MODE, None)
        if explicit in (EXTERNAL_MODE_DISABLED, EXTERNAL_MODE_APIFY, EXTERNAL_MODE_CUSTOM_REST):
            return str(explicit)
        # Seamless migration for v0.1.0 / v0.1.1 configs using legacy byo_enabled
        if bool(self._get_opt(CONF_BYO_ENABLED, False)) and self.byo_url:
            return EXTERNAL_MODE_CUSTOM_REST
        return EXTERNAL_MODE_DISABLED

    @property
    def external_routing(self) -> str:
        """Configured external provider store routing mode."""
        return str(self._get_opt(CONF_EXTERNAL_ROUTING, ROUTING_WOOLWORTHS_ONLY))

    @property
    def external_timeout_seconds(self) -> float:
        """Configured timeout for Apify / Custom REST calls."""
        return max(
            10.0,
            float(self._get_opt(CONF_EXTERNAL_TIMEOUT_SECONDS, DEFAULT_EXTERNAL_TIMEOUT_SECONDS)),
        )

    @property
    def apify_actor_id(self) -> str:
        """Configured Apify actor ID."""
        return str(self._get_opt(CONF_APIFY_ACTOR_ID, DEFAULT_APIFY_ACTOR_ID)).strip()

    @property
    def byo_enabled(self) -> bool:
        """Whether an external provider (Apify or Custom REST) is active."""
        return self.external_provider_mode != EXTERNAL_MODE_DISABLED

    @property
    def byo_url(self) -> str:
        """Configured Custom REST endpoint URL."""
        return str(self._get_opt(CONF_BYO_URL, "")).strip()

    @property
    def byo_token(self) -> str | None:
        """Configured Apify / Custom REST bearer token (kept internal; never exposed to frontend)."""
        token = str(self._get_opt(CONF_BYO_TOKEN, "")).strip()
        return token or None

    def byo_mode_for(self, retailer: RetailerId) -> str:
        """Return effective external routing ('none', 'fallback', 'override') for a store."""
        mode = self.external_provider_mode
        if mode == EXTERNAL_MODE_DISABLED:
            return BYO_MODE_NONE
        if mode == EXTERNAL_MODE_CUSTOM_REST and not self.byo_url:
            return BYO_MODE_NONE
        if mode == EXTERNAL_MODE_APIFY and (not self.apify_actor_id or not self.byo_token):
            return BYO_MODE_NONE

        # Legacy v0.1.0/v0.1.1 per-store override keys when external_provider_mode wasn't set yet
        if CONF_EXTERNAL_PROVIDER_MODE not in self.entry.options:
            key_map = {
                RetailerId.WOOLWORTHS: CONF_BYO_WOOLWORTHS_MODE,
                RetailerId.COLES: CONF_BYO_COLES_MODE,
                RetailerId.ALDI: CONF_BYO_ALDI_MODE,
            }
            return str(self._get_opt(key_map[retailer], BYO_MODE_NONE))

        routing = self.external_routing
        if routing == ROUTING_ALL_ENABLED:
            return BYO_MODE_OVERRIDE
        if routing == ROUTING_BLOCKED_FALLBACK:
            return BYO_MODE_FALLBACK
        # Default: woolworths_only (keeps ALDI & Coles direct/free)
        return BYO_MODE_OVERRIDE if retailer == RetailerId.WOOLWORTHS else BYO_MODE_NONE

    def _rebuild_throttlers(self) -> None:
        interval = self.throttle_seconds
        self._throttlers = {r: RetailerThrottler(interval) for r in ALL_RETAILERS}

    def build_direct_provider(self, retailer: RetailerId) -> PriceProvider:
        session = async_get_clientsession(self.hass)
        throttler = self._throttlers[retailer]
        if retailer == RetailerId.WOOLWORTHS:
            return WoolworthsProvider(session, throttler=throttler)
        if retailer == RetailerId.COLES:
            return ColesProvider(session, throttler=throttler)
        return AldiProvider(session, throttler=throttler)

    def _build_external_provider(self, retailer: RetailerId) -> PriceProvider:
        session = async_get_clientsession(self.hass)
        if self.external_provider_mode == EXTERNAL_MODE_APIFY:
            return ApifyProvider(
                session=session,
                retailer=retailer,
                actor_id=self.apify_actor_id,
                token=self.byo_token or "",
                throttler=self._throttlers[retailer],
                timeout_seconds=self.external_timeout_seconds,
            )
        return ByoRestProvider(
            session=session,
            retailer=retailer,
            endpoint_url=self.byo_url,
            token=self.byo_token,
            throttler=self._throttlers[retailer],
            timeout_seconds=self.external_timeout_seconds,
        )

    async def async_initialize(self) -> None:
        """Load persisted store and compute initial basket summary."""
        await self.store.async_load()
        for retailer in ALL_RETAILERS:
            if retailer not in self.enabled_stores:
                self.provider_health[retailer] = ProviderHealth(
                    retailer=retailer, status="disabled"
                )
        self._recompute_summary()
        self.async_set_updated_data(self.summary)
        # Always armed: a voucher can be added from the card at any time.
        self._unsub_midnight = async_track_time_change(
            self.hass, self._async_check_monthly_reset, hour=0, minute=0, second=0
        )

    async def async_shutdown_cleanup(self) -> None:
        """Cancel timers on integration unload."""
        if self._debounce_handle is not None:
            self._debounce_handle.cancel()
            self._debounce_handle = None
        if self._unsub_midnight is not None:
            self._unsub_midnight()
            self._unsub_midnight = None

    @callback
    def _async_check_monthly_reset(self, now: datetime) -> None:
        """Publish renewed availability at local midnight on a configured reset day."""
        if any(
            opportunity.voucher.resets_on <= now.date().isoformat()
            for opportunity in self.summary.monthly_opportunities.values()
        ):
            self._broadcast_update()

    async def _async_update_data(self) -> BasketSummary:
        """Periodic background refresh honoring cache TTL."""
        await self.async_refresh_prices(force=False)
        return self.summary

    def add_ws_listener(self, callback: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Register a WebSocket subscriber for state pushes."""
        self._ws_listeners.append(callback)

        def _unsub() -> None:
            if callback in self._ws_listeners:
                self._ws_listeners.remove(callback)

        return _unsub

    def _broadcast_update(self) -> None:
        """Recompute summary, update HA entities, and push to WebSocket clients."""
        self._recompute_summary()
        self.async_set_updated_data(self.summary)
        if self._ws_listeners:
            payload = self.get_frontend_payload()
            for cb in list(self._ws_listeners):
                try:
                    cb(payload)
                except Exception:  # pragma: no cover - defensive subscriber isolation
                    _LOGGER.exception("Failed notifying WebSocket listener")

    def _recompute_summary(self) -> None:
        discounts = self.store_discounts
        today = dt_util.now().date()
        vouchers = {}
        for retailer, discount in discounts.items():
            if discount.monthly_discount_pct <= 0:
                continue
            period, resets_on = monthly_period(today, discount.reset_day)
            used_period, applied_period = self.store.monthly_voucher(retailer)
            used = used_period == period
            vouchers[retailer] = MonthlyVoucher(
                used, not used and applied_period == period, resets_on
            )

        items = self.store.items
        picks, summary = optimize_basket(
            items,
            self.enabled_stores,
            ranking_mode=self.ranking_mode,
            discounts=discounts,
            vouchers=vouchers,
        )
        for item in items:
            if item.bought and item.bought_store is None:
                item.bought_store = picks[item.uid]
            elif not item.bought and not item.manual_store_override:
                item.selected_store = picks.get(item.uid)
        self.summary = summary

    @property
    def overall_provider_status(self) -> str:
        """Compute rolled-up provider health ('ok', 'cached', or 'degraded')."""
        statuses = [self.provider_health[r].status for r in self.enabled_stores]
        if any(
            s in {"blocked", "rate_limited", "error", "auth_error", "quota_exceeded"}
            for s in statuses
        ):
            return "degraded"
        if any(s == "cached" for s in statuses):
            return "cached"
        return "ok"

    def get_frontend_payload(self) -> dict[str, Any]:
        """Build sanitized state payload for WebSocket subscribers (zero credentials)."""
        discounts = self.store_discounts
        return {
            "entry_id": self.entry.entry_id,
            "list_name": self.list_name,
            "postcode": self.postcode,
            "enabled_stores": [str(s) for s in self.enabled_stores],
            "ranking_mode": self.ranking_mode,
            "store_discounts": {
                str(r): asdict(discounts.get(r) or self._configured_discount(r))
                for r in ALL_RETAILERS
            },
            "byo_enabled": self.byo_enabled,
            "external_provider_mode": self.external_provider_mode,
            "external_routing": self.external_routing,
            "overall_provider_status": self.overall_provider_status,
            "provider_health": {str(r): self.provider_health[r].to_dict() for r in ALL_RETAILERS},
            "items": [item.to_dict(discounts) for item in self.store.items],
            "summary": self.summary.to_dict(),
        }

    async def async_update_store_options(self, changes: dict[str, Any]) -> None:
        """Save validated store options and apply them without reloading the entry."""
        previous_stores = self.enabled_stores
        previous_postcode = self.postcode
        previous_ranking = self.ranking_mode
        self.hass.config_entries.async_update_entry(
            self.entry, options=self._merged_options(changes)
        )

        stores = self.enabled_stores
        added = [r for r in stores if r not in previous_stores]
        removed = [r for r in previous_stores if r not in stores]
        self._reset_health(added, removed)
        active = [item for item in self.store.items if not item.bought]
        for item in active:
            self._drop_stores(item, removed)
        if self.ranking_mode != previous_ranking:
            self._rerank(active)

        await self.store.async_save()
        self._broadcast_update()
        if added or self.postcode != previous_postcode:
            for item in active:
                self._schedule_debounced_lookup(item.uid)

    def _merged_options(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Overlay changes on the saved options, merging discounts field by field."""
        options = {**self.entry.options, **changes}
        if CONF_STORE_DISCOUNTS in changes:
            discounts = dict(self.entry.options.get(CONF_STORE_DISCOUNTS, {}))
            for retailer, values in changes[CONF_STORE_DISCOUNTS].items():
                discounts[retailer] = asdict(
                    StoreDiscount(**{**discounts.get(retailer, {}), **values})
                )
            options[CONF_STORE_DISCOUNTS] = discounts
        return options

    def _reset_health(self, added: list[RetailerId], removed: list[RetailerId]) -> None:
        for retailer in added:
            self.provider_health[retailer] = ProviderHealth(
                retailer=retailer, pricing_scope=_DEFAULT_PRICING_SCOPE[retailer]
            )
        for retailer in removed:
            self.provider_health[retailer] = ProviderHealth(retailer=retailer, status="disabled")

    @staticmethod
    def _drop_stores(item: GroceryItem, removed: list[RetailerId]) -> None:
        for retailer in removed:
            item.matches.pop(retailer, None)
        if item.selected_store in removed:
            item.selected_store = None
            item.manual_store_override = False

    def _rerank(self, items: list[GroceryItem]) -> None:
        """Re-order held candidates, with no new lookups."""
        for item in items:
            for retailer in self.enabled_stores:
                if retailer in item.candidates:
                    self._rank_store(item, retailer, item.candidates[retailer])

    def _rank_store(
        self, item: GroceryItem, store: RetailerId, candidates: list[ProductCandidate]
    ) -> None:
        """Rank one store's candidates, keeping the item's chosen or pinned product first."""
        record = self.store.get_pinned(item.normalized_query)
        chosen_id = item.preferred.get(store)
        if chosen_id:
            snapshot = next(
                (
                    c
                    for c in [item.matches.get(store), *item.candidates.get(store, [])]
                    if c is not None and c.product_id == chosen_id
                ),
                None,
            )
            first_id = chosen_id
        else:
            first_id = record.pinned_ids.get(store) if record else item.pinned.get(store)
            snapshot = record.snapshots.get(store) if record else None
            if first_id:
                item.pinned[store] = first_id

        best, top = rank_candidates(
            item.name,
            candidates,
            ranking_mode=self.ranking_mode,
            pinned_product_id=first_id,
            pinned_snapshot=snapshot,
            max_candidates=self.max_candidates,
        )
        item.candidates[store] = top
        if best is not None:
            item.matches[store] = best
        else:
            item.matches.pop(store, None)

    async def async_set_monthly_voucher(
        self, retailer: str, *, apply: bool | None = None, used: bool | None = None
    ) -> None:
        """Apply the voucher to a trip or record its use in the current period."""
        store = RetailerId(retailer)
        discount = self.store_discounts.get(store)
        if discount is None or discount.monthly_discount_pct <= 0:
            raise HomeAssistantError("This store has no monthly voucher configured")

        async with self._voucher_lock:
            period, _ = monthly_period(dt_util.now().date(), discount.reset_day)
            previous_used, previous_applied = self.store.monthly_voucher(store)
            used_period, applied_period = previous_used, previous_applied
            if used is True:
                used_period, applied_period = period, None
            elif used is False and used_period == period:
                used_period = None
            if apply is True and used_period == period:
                raise HomeAssistantError("This month's voucher has already been used")
            if apply is not None:
                applied_period = period if apply else None

            self.store.set_monthly_voucher(
                store, used_period=used_period, applied_for_trip=applied_period
            )
            try:
                await self.store.async_save()
            except Exception:
                self.store.set_monthly_voucher(
                    store, used_period=previous_used, applied_for_trip=previous_applied
                )
                raise
            self._broadcast_update()

    def _schedule_debounced_lookup(self, uid: str) -> None:
        """Debounce live lookups when adding/renaming items quickly."""
        self._pending_lookup_uids.add(uid)
        if self._debounce_handle is not None:
            self._debounce_handle.cancel()

        def _trigger() -> None:
            self._debounce_handle = None
            uids = list(self._pending_lookup_uids)
            self._pending_lookup_uids.clear()
            self.hass.async_create_task(self._async_lookup_uids(uids, force=False))

        self._debounce_handle = self.hass.loop.call_later(DEFAULT_DEBOUNCE_SECONDS, _trigger)

    async def _async_lookup_uids(self, uids: list[str], *, force: bool) -> None:
        async with self._lookup_lock:
            changed = False
            for uid in uids:
                item = self.store.get_item(uid)
                if item is None or item.bought:
                    continue
                await self._async_lookup_item(item, force=force)
                changed = True
            if changed:
                await self.store.async_save()
                self._broadcast_update()

    async def _fetch_for_retailer(
        self,
        retailer: RetailerId,
        query: str,
        normalized_query: str,
        *,
        force: bool,
    ) -> list[ProductCandidate]:
        """Fetch candidates for one retailer with fresh/stale cache and BYO fallback."""
        now_iso = datetime.now(UTC).isoformat()
        postcode = self.postcode

        if not force:
            cached, is_stale = self.store.get_cache(
                retailer,
                postcode,
                normalized_query,
                ttl_hours=self.cache_ttl_hours,
                stale_days=self.stale_fallback_days,
            )
            if cached is not None and not is_stale:
                self.provider_health[retailer] = ProviderHealth(
                    retailer=retailer,
                    status="ok",
                    last_success_at=self.provider_health[retailer].last_success_at or now_iso,
                    last_error=None,
                    source=self.provider_health[retailer].source,
                    pricing_scope=self.provider_health[retailer].pricing_scope,
                )
                return cached

        byo_mode = self.byo_mode_for(retailer)
        result: ProviderResult
        if byo_mode == BYO_MODE_OVERRIDE:
            result = await self._build_external_provider(retailer).search(
                query, postcode, self.max_candidates
            )
        else:
            result = await self.build_direct_provider(retailer).search(
                query, postcode, self.max_candidates
            )
            if byo_mode == BYO_MODE_FALLBACK and (result.status != "ok" or not result.candidates):
                ext_result = await self._build_external_provider(retailer).search(
                    query, postcode, self.max_candidates
                )
                if ext_result.status == "ok" or ext_result.status in {
                    "auth_error",
                    "quota_exceeded",
                }:
                    result = ext_result

        if result.status == "ok":
            self.store.set_cache(retailer, postcode, normalized_query, result.candidates)
            self.provider_health[retailer] = ProviderHealth(
                retailer=retailer,
                status="ok",
                last_success_at=now_iso,
                last_error=None,
                source=result.source,
                pricing_scope=result.pricing_scope,
            )
            return result.candidates

        # Lookup failed / blocked / rate_limited: serve stale cache if available
        fallback_cached, _ = self.store.get_cache(
            retailer,
            postcode,
            normalized_query,
            ttl_hours=self.cache_ttl_hours,
            stale_days=self.stale_fallback_days,
        )
        self.provider_health[retailer] = ProviderHealth(
            retailer=retailer,
            status=result.status,
            last_success_at=self.provider_health[retailer].last_success_at,
            last_error=result.error,
            source=result.source,
            pricing_scope=result.pricing_scope,
        )
        if fallback_cached is not None:
            return [c.as_cached() for c in fallback_cached]
        return []

    async def _async_lookup_item(self, item: GroceryItem, *, force: bool) -> None:
        """Concurrently fetch and rank candidates across all enabled stores for one item."""
        stores = self.enabled_stores
        tasks = [
            self._fetch_for_retailer(store, item.name, item.normalized_query, force=force)
            for store in stores
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for store, outcome in zip(stores, results, strict=True):
            if isinstance(outcome, BaseException):
                _LOGGER.warning("Retailer %s lookup raised %s", store, type(outcome).__name__)
                self.provider_health[store] = ProviderHealth(
                    retailer=store,
                    status="error",
                    last_success_at=self.provider_health[store].last_success_at,
                    last_error=type(outcome).__name__,
                    source=self.provider_health[store].source,
                )
                candidates = item.candidates.get(store, [])
            else:
                candidates = outcome if outcome else item.candidates.get(store, [])

            self._rank_store(item, store, candidates)

        # Remove matches from disabled stores
        for r in ALL_RETAILERS:
            if r not in stores:
                self.provider_health[r] = ProviderHealth(retailer=r, status="disabled")
                item.matches.pop(r, None)

    async def async_add_item(
        self,
        name: str,
        *,
        quantity: int = 1,
        trigger_lookup: bool = True,
        suggestion: tuple[str, str] | None = None,
    ) -> GroceryItem:
        """Add a new shopping list item and schedule debounced lookup."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Item name cannot be empty")
        norm = normalize_query(clean_name)
        uid = uuid.uuid4().hex[:12]

        pinned_record = self.store.get_pinned(norm)
        item = GroceryItem(
            uid=uid,
            name=clean_name,
            normalized_query=norm,
            quantity=max(1, int(quantity)),
            pinned=dict(pinned_record.pinned_ids) if pinned_record else {},
        )
        if suggestion is not None:
            self._prefill_from_suggestion(item, RetailerId(suggestion[0]), suggestion[1])
        self.store.upsert_item(item)
        await self.store.async_save()
        self._broadcast_update()

        if trigger_lookup:
            self._schedule_debounced_lookup(uid)
        return item

    def _prefill_from_suggestion(
        self, item: GroceryItem, retailer: RetailerId, product_id: str
    ) -> None:
        """Show the picked product at once and keep it chosen for this item."""
        candidate = self.suggestions.offered(retailer, product_id)
        if candidate is None or retailer not in self.enabled_stores:
            return
        item.matches[retailer] = candidate
        item.candidates[retailer] = [candidate]
        item.preferred[retailer] = product_id
        item.pinned.pop(retailer, None)

    async def async_update_item(
        self,
        uid: str,
        *,
        name: str | None = None,
        quantity: int | None = None,
        selected_store: str | None = None,
        clear_store_override: bool = False,
    ) -> GroceryItem:
        """Update item name, quantity, or manual store override."""
        item = self.store.get_item(uid)
        if item is None:
            raise KeyError(f"Unknown item uid: {uid}")

        name_changed = False
        if name is not None:
            clean_name = name.strip()
            if clean_name and clean_name != item.name:
                item.name = clean_name
                item.normalized_query = normalize_query(clean_name)
                pinned_record = self.store.get_pinned(item.normalized_query)
                item.pinned = dict(pinned_record.pinned_ids) if pinned_record else {}
                item.preferred = {}
                name_changed = True

        if quantity is not None:
            item.quantity = max(1, int(quantity))

        if clear_store_override:
            item.manual_store_override = False
            item.selected_store = None
        elif selected_store is not None:
            if selected_store == "":
                item.manual_store_override = False
                item.selected_store = None
            else:
                item.selected_store = RetailerId(selected_store)
                item.manual_store_override = True

        await self.store.async_save()
        self._broadcast_update()

        if name_changed and not item.bought:
            self._schedule_debounced_lookup(uid)
        return item

    async def async_toggle_bought(
        self,
        uid: str,
        *,
        bought: bool,
        bought_store: str | None = None,
    ) -> GroceryItem:
        """Mark an item as bought or unbought."""
        item = self.store.get_item(uid)
        if item is None:
            raise KeyError(f"Unknown item uid: {uid}")

        item.bought = bool(bought)
        if item.bought:
            item.bought_at = datetime.now(UTC).isoformat()
            if bought_store:
                item.bought_store = RetailerId(bought_store)
            elif item.selected_store is not None:
                item.bought_store = item.selected_store
        else:
            item.bought_at = None
            item.bought_store = None

        await self.store.async_save()
        self._broadcast_update()
        return item

    async def async_remove_item(self, uid: str) -> bool:
        """Delete an item from the shopping list."""
        removed = self.store.remove_item(uid) is not None
        if removed:
            await self.store.async_save()
            self._broadcast_update()
        return removed

    async def async_clear_bought(self, store: str | None = None) -> int:
        """Remove bought items (all or for one store) while keeping pinned SKU mappings."""
        retailer = RetailerId(store) if store else None
        removed = self.store.clear_bought(retailer)
        if removed > 0:
            await self.store.async_save()
            self._broadcast_update()
        return removed

    async def async_select_candidate(
        self,
        uid: str,
        retailer: str,
        product_id: str,
        *,
        pin: bool = False,
    ) -> GroceryItem:
        """Swap active candidate for this trip and optionally pin SKU for future lists."""
        item = self.store.get_item(uid)
        if item is None:
            raise KeyError(f"Unknown item uid: {uid}")

        store = RetailerId(retailer)
        candidates = item.candidates.get(store, [])
        chosen = next((c for c in candidates if c.product_id == product_id), None)
        if chosen is None:
            existing = item.matches.get(store)
            if existing is not None and existing.product_id == product_id:
                chosen = existing
        if chosen is None:
            raise KeyError(f"Candidate {product_id} not found for {store}")

        item.matches[store] = chosen
        if store in item.preferred:
            item.preferred[store] = chosen.product_id
        if pin:
            self.store.pin_match(item.normalized_query, store, chosen)
            item.pinned[store] = chosen.product_id

        await self.store.async_save()
        self._broadcast_update()
        return item

    async def async_pin_product_by_query(
        self,
        query: str,
        retailer: str,
        product_id: str,
    ) -> bool:
        """Pin a SKU by query string (used by HA service)."""
        norm = normalize_query(query)
        store = RetailerId(retailer)

        # Locate matching candidate on any existing item or cache
        chosen: ProductCandidate | None = None
        for item in self.store.items:
            if item.normalized_query == norm:
                chosen = next(
                    (c for c in item.candidates.get(store, []) if c.product_id == product_id),
                    None,
                )
                if chosen is not None:
                    break

        if chosen is None:
            cached, _ = self.store.get_cache(
                store,
                self.postcode,
                norm,
                ttl_hours=self.cache_ttl_hours,
                stale_days=self.stale_fallback_days,
            )
            if cached:
                chosen = next((c for c in cached if c.product_id == product_id), None)

        if chosen is None:
            return False

        self.store.pin_match(norm, store, chosen)
        for item in self.store.items:
            if item.normalized_query == norm:
                item.pinned[store] = chosen.product_id
                item.preferred.pop(store, None)
                item.matches[store] = chosen

        await self.store.async_save()
        self._broadcast_update()
        return True

    async def async_unpin_match(self, normalized_query: str, retailer: str) -> bool:
        """Remove a permanent SKU pin for a normalized query and store."""
        norm = normalize_query(normalized_query)
        store = RetailerId(retailer)
        removed = self.store.unpin_match(norm, store)
        for item in self.store.items:
            if item.normalized_query == norm:
                item.pinned.pop(store, None)
                best, top = rank_candidates(
                    item.name,
                    item.candidates.get(store, []),
                    ranking_mode=self.ranking_mode,
                    max_candidates=self.max_candidates,
                )
                item.candidates[store] = top
                if best is not None:
                    item.matches[store] = best
        if removed:
            await self.store.async_save()
            self._broadcast_update()
        return removed

    async def async_refresh_prices(
        self,
        *,
        uid: str | None = None,
        force: bool = False,
    ) -> None:
        """Refresh prices for a single item or all active items."""
        if uid is not None:
            uids = [uid]
        else:
            uids = [item.uid for item in self.store.items if not item.bought]
        if not uids:
            self._broadcast_update()
            return
        await self._async_lookup_uids(uids, force=force)
