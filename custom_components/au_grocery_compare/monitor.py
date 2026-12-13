"""Daily price and deal monitor: one batched provider run per store for all tracked products."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    BYO_MODE_FALLBACK,
    BYO_MODE_OVERRIDE,
    CONF_DEALS_MIN_DISCOUNT_PCT,
    CONF_DEALS_MONTHLY_RUN_CAP,
    CONF_DEALS_NOTIFY_SERVICE,
    CONF_DEALS_RENOTIFY,
    CONF_HISTORY_RETENTION_MONTHS,
    CONF_MONITOR_CHECK_DAYS,
    CONF_MONITOR_CHECK_TIME,
    DEALS_STARTUP_DELAY_SECONDS,
    DEFAULT_DEALS_MIN_DISCOUNT_PCT,
    DEFAULT_DEALS_MONTHLY_RUN_CAP,
    DEFAULT_DEALS_RENOTIFY,
    DEFAULT_HISTORY_RETENTION_MONTHS,
    DEFAULT_MONITOR_CHECK_DAYS,
    DEFAULT_MONITOR_CHECK_TIME,
    EVENT_DEAL_FOUND,
    RETAILER_LABELS,
)
from .deals import WatchEntry, WatchState, evaluate_watch
from .models import ProductCandidate, RetailerId

if TYPE_CHECKING:
    from .coordinator import GroceryCompareCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Target:
    """One product lookup the monitor performs for a store."""

    retailer: RetailerId
    query: str
    product_id: str | None


class PriceMonitor:
    """Checks watched and listed products on a schedule, recording history and deals."""

    def __init__(self, coordinator: GroceryCompareCoordinator) -> None:
        self._c = coordinator
        self._lock = asyncio.Lock()
        self._unsubs: list[Any] = []

    # ---- settings -------------------------------------------------------------------------
    def _opt(self, key: str, default: Any) -> Any:
        return self._c._get_opt(key, default)

    @property
    def check_time(self) -> time:
        """Local time of day the daily check runs."""
        parsed = dt_util.parse_time(str(self._opt(CONF_MONITOR_CHECK_TIME, "")))
        return parsed or dt_util.parse_time(DEFAULT_MONITOR_CHECK_TIME) or time(6, 0)

    @property
    def check_days(self) -> int:
        """Days between checks."""
        return max(1, int(self._opt(CONF_MONITOR_CHECK_DAYS, DEFAULT_MONITOR_CHECK_DAYS)))

    @property
    def min_discount_pct(self) -> float:
        """Minimum discount that counts as a deal."""
        return float(self._opt(CONF_DEALS_MIN_DISCOUNT_PCT, DEFAULT_DEALS_MIN_DISCOUNT_PCT))

    @property
    def run_cap(self) -> int:
        """Maximum external provider runs per calendar month."""
        return max(0, int(self._opt(CONF_DEALS_MONTHLY_RUN_CAP, DEFAULT_DEALS_MONTHLY_RUN_CAP)))

    @property
    def retention_months(self) -> int:
        """Months of price history kept."""
        return max(
            1, int(self._opt(CONF_HISTORY_RETENTION_MONTHS, DEFAULT_HISTORY_RETENTION_MONTHS))
        )

    @property
    def notify_service(self) -> str:
        """Optional notify service (empty = event only)."""
        return str(self._opt(CONF_DEALS_NOTIFY_SERVICE, "")).strip()

    @property
    def renotify(self) -> bool:
        """Whether a deal that is still on is announced again on every check."""
        return bool(self._opt(CONF_DEALS_RENOTIFY, DEFAULT_DEALS_RENOTIFY))

    # ---- run accounting -------------------------------------------------------------------
    @property
    def runs_used(self) -> int:
        """External provider runs used this calendar month."""
        runs = self._c.store.monitor_state.get("runs", {})
        return int(runs.get("count", 0)) if runs.get("period") == self._period() else 0

    @property
    def last_check(self) -> str | None:
        """ISO timestamp of the last completed check."""
        return self._c.store.monitor_state.get("last_check")

    @staticmethod
    def _period() -> str:
        return dt_util.now().strftime("%Y-%m")

    def _count_run(self) -> None:
        self._c.store.monitor_state["runs"] = {
            "period": self._period(),
            "count": self.runs_used + 1,
        }

    # ---- scheduling -----------------------------------------------------------------------
    def start(self) -> None:
        """Arm the daily schedule and a delayed catch-up for a missed run."""
        hass: HomeAssistant = self._c.hass
        at = self.check_time
        self._unsubs.append(
            async_track_time_change(
                hass, self._on_schedule, hour=at.hour, minute=at.minute, second=at.second
            )
        )
        self._unsubs.append(async_call_later(hass, DEALS_STARTUP_DELAY_SECONDS, self._on_startup))

    def stop(self) -> None:
        """Cancel schedules."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    def _is_due(self, now: datetime) -> bool:
        last = self._c.store.monitor_state.get("last_check_date")
        if not last:
            return True
        try:
            return (now.date() - datetime.fromisoformat(last).date()).days >= self.check_days
        except ValueError:
            return True

    @callback
    def _on_schedule(self, now: datetime) -> None:
        if self._is_due(dt_util.now()):
            self._c.hass.async_create_background_task(
                self.async_check(), f"{self._c.name}_monitor_check"
            )

    @callback
    def _on_startup(self, _now: datetime) -> None:
        now = dt_util.now()
        if self._is_due(now) and now.time() >= self.check_time:
            self._c.hass.async_create_background_task(
                self.async_check(), f"{self._c.name}_monitor_catch_up"
            )

    # ---- targets --------------------------------------------------------------------------
    def targets(self) -> list[Target]:
        """Everything worth checking: watched products and the active list, per store."""
        found: dict[tuple[RetailerId, str, str | None], Target] = {}
        for watch in self._c.store.watches:
            if watch.retailer in self._c.enabled_stores:
                target = Target(watch.retailer, watch.query, watch.product_id)
                found[(target.retailer, target.query, target.product_id)] = target
        for item in self._c.store.items:
            if item.bought:
                continue
            for retailer in self._c.enabled_stores:
                match = item.matches.get(retailer)
                target = Target(retailer, item.search_query, match.product_id if match else None)
                found[(target.retailer, target.query, target.product_id)] = target
        return list(found.values())

    # ---- checking -------------------------------------------------------------------------
    async def async_check(self) -> None:
        """Run one check: a single batched run per store, then record and announce."""
        async with self._lock:
            targets = self.targets()
            if not targets:
                return
            pools: dict[RetailerId, list[ProductCandidate]] = {}
            for retailer in {t.retailer for t in targets}:
                queries = list(dict.fromkeys(t.query for t in targets if t.retailer == retailer))
                pool = await self._fetch_pool(retailer, queries)
                if pool is not None:
                    pools[retailer] = pool

            self._record_history(targets, pools)
            for watch in self._c.store.watches:
                if watch.retailer in pools:
                    await self._update_watch(watch, pools[watch.retailer])
            await self._finish_check()

    def _record_history(
        self, targets: list[Target], pools: dict[RetailerId, list[ProductCandidate]]
    ) -> None:
        today = dt_util.now().date()
        for target in targets:
            if target.retailer not in pools:
                continue
            candidate, _ = evaluate_watch(
                WatchEntry("", "", target.retailer, target.query, target.product_id),
                pools[target.retailer],
                min_percent=self.min_discount_pct,
                max_candidates=self._c.max_candidates,
            )
            if candidate is not None:
                self._c.store.history.record(candidate, today)
        self._c.store.history.prune(today, self.retention_months)

    async def _finish_check(self) -> None:
        state = self._c.store.monitor_state
        state["last_check"] = datetime.now(UTC).isoformat()
        state["last_check_date"] = dt_util.now().isoformat()
        await self._c.store.async_save()
        self._c.offer_deals()
        self._c.broadcast_update()

    async def _update_watch(self, watch: WatchEntry, pool: list[ProductCandidate]) -> None:
        candidate, deal = evaluate_watch(
            watch,
            pool,
            min_percent=self.min_discount_pct,
            max_candidates=self._c.max_candidates,
        )
        previous = self._c.store.watch_state(watch.watch_id)
        state = WatchState(
            checked_at=datetime.now(UTC).isoformat(),
            candidate=candidate if candidate is not None else previous.candidate,
            deal=deal if candidate is not None else previous.deal,
            notified_key=previous.notified_key if (deal or candidate is None) else None,
        )
        self._c.store.set_watch_state(watch.watch_id, state)
        await self._announce(watch, state)

    async def _announce(self, watch: WatchEntry, state: WatchState) -> None:
        key = state.deal_key
        if key is None or (key == state.notified_key and not self.renotify):
            return
        state.notified_key = key
        deal, candidate = state.deal, state.candidate
        if deal is None or candidate is None:  # pragma: no cover - guarded by deal_key
            return
        store_name = RETAILER_LABELS[str(watch.retailer)]
        data = {
            "watch_id": watch.watch_id,
            "name": candidate.name,
            "store": str(watch.retailer),
            "kind": deal.kind,
            "price": deal.price_aud,
            "was_price": deal.was_price_aud,
            "percent_off": deal.percent_off,
            "saving": deal.saving_aud,
            "ends_at": deal.ends_at,
            "product_url": candidate.product_url,
        }
        self._c.hass.bus.async_fire(EVENT_DEAL_FOUND, data)
        service = self.notify_service
        if service:
            domain, _, name = service.partition(".")
            message = (
                f"{candidate.name}: ${deal.price_aud:.2f} (was ${deal.was_price_aud:.2f}) "
                f"at {store_name}, {deal.percent_off:g}% off"
            )
            try:
                await self._c.hass.services.async_call(
                    domain, name, {"title": "Deal on your watch list", "message": message}
                )
            except Exception:
                _LOGGER.warning("Could not send deal notification via %s", service, exc_info=True)

    async def _fetch_pool(
        self, retailer: RetailerId, queries: list[str]
    ) -> list[ProductCandidate] | None:
        """Return candidates for a store, or None when nothing could be fetched."""
        c = self._c
        mode = c.byo_mode_for(retailer)
        if mode == BYO_MODE_OVERRIDE:
            return await self._fetch_external(retailer, queries)
        pool = await self._search_each(c.build_direct_provider(retailer), queries)
        if mode == BYO_MODE_FALLBACK and not pool:
            return await self._fetch_external(retailer, queries)
        return pool

    async def _search_each(
        self, provider: Any, queries: list[str], *, metered: bool = False
    ) -> list[ProductCandidate] | None:
        """One search per term; None when no search succeeded."""
        pool: list[ProductCandidate] = []
        answered = False
        for query in queries:
            if metered:
                if self.runs_used >= self.run_cap:
                    break
                self._count_run()
            result = await provider.search(query, self._c.postcode, self._c.max_candidates)
            if result.status == "ok":
                answered = True
                pool.extend(result.candidates)
        return pool if answered else None

    async def _fetch_external(
        self, retailer: RetailerId, queries: list[str]
    ) -> list[ProductCandidate] | None:
        if self.runs_used >= self.run_cap:
            _LOGGER.debug("Monthly external run cap reached; skipping %s", retailer)
            return None
        c = self._c
        provider = c._build_external_provider(retailer)
        batch = getattr(provider, "search_terms", None)
        if batch is None:
            return await self._search_each(provider, queries, metered=True)
        self._count_run()
        result = await batch(queries, c.postcode, c.max_candidates)
        if result.status != "ok":
            _LOGGER.warning("Deal check for %s failed: %s", retailer, result.error)
            return None
        return result.candidates
