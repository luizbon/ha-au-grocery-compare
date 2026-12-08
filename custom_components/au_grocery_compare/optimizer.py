"""Basket optimizer for AU Grocery Compare."""

from __future__ import annotations

from .const import RANKING_PACK_PRICE, RANKING_UNIT_PRICE
from .models import (
    BasketSummary,
    GroceryItem,
    MonthlyOpportunity,
    MonthlyVoucher,
    ProductCandidate,
    RetailerId,
    StoreBucketMetrics,
    StoreDiscount,
)


def pick_best_store(
    item: GroceryItem,
    enabled_stores: list[RetailerId],
    ranking_mode: str = RANKING_UNIT_PRICE,
    *,
    matches: dict[RetailerId, ProductCandidate] | None = None,
) -> RetailerId | None:
    """Choose the best retailer for an item, honoring manual store overrides."""
    if item.manual_store_override and item.selected_store in enabled_stores:
        return item.selected_store

    if matches is None:
        matches = item.matches
    available = [(store, matches[store]) for store in enabled_stores if store in matches]
    if not available:
        return None

    units = {cand.unit_measure for _, cand in available}
    use_unit = (
        ranking_mode != RANKING_PACK_PRICE
        and len(units) == 1
        and all(
            cand.unit_measure and cand.effective_unit_price_aud is not None for _, cand in available
        )
    )

    def sort_key(pair: tuple[RetailerId, ProductCandidate]) -> tuple[float, float]:
        _, cand = pair
        pack = cand.effective_price_aud
        unit = cand.effective_unit_price_aud
        return (unit if use_unit and unit is not None else pack, pack)

    return min(available, key=sort_key)[0]


def optimize_basket(
    items: list[GroceryItem],
    enabled_stores: list[RetailerId],
    ranking_mode: str = RANKING_UNIT_PRICE,
    *,
    discounts: dict[RetailerId, StoreDiscount] | None = None,
    vouchers: dict[RetailerId, MonthlyVoucher] | None = None,
) -> tuple[dict[str, RetailerId | None], BasketSummary]:
    """Price the current split, single-store alternatives, and monthly voucher opportunities."""
    discounts = discounts or {}
    vouchers = vouchers or {}
    picks: dict[str, RetailerId | None] = {}
    store_totals = dict.fromkeys(enabled_stores, 0.0)
    store_matched_counts = dict.fromkeys(enabled_stores, 0)
    buckets = {store: StoreBucketMetrics() for store in enabled_stores}
    active_lines: list[tuple[RetailerId | None, dict[RetailerId, float]]] = []
    unmatched_count = 0

    for item in items:
        matches = {
            store: candidate.with_discount(discounts[store].always_on_discount_pct)
            if store in discounts
            else candidate
            for store, candidate in item.matches.items()
            if store in buckets
        }
        qty = max(1, int(item.quantity))
        line_totals = {store: cand.effective_price_aud * qty for store, cand in matches.items()}
        picked = pick_best_store(item, enabled_stores, ranking_mode, matches=matches)

        if item.bought:
            bought_store = item.bought_store or item.selected_store or picked
            picks[item.uid] = bought_store
            if bought_store in buckets:
                buckets[bought_store].bought_count += 1
                buckets[bought_store].bought_total_aud += line_totals.get(bought_store, 0.0)
            continue

        picks[item.uid] = picked
        active_lines.append((picked, line_totals))
        if picked is None:
            unmatched_count += 1
        elif picked in buckets:
            buckets[picked].remaining_count += 1
            buckets[picked].remaining_total_aud += line_totals.get(picked, 0.0)

        for store, line_total in line_totals.items():
            store_matched_counts[store] += 1
            store_totals[store] += line_total

    baseline_split = sum(bucket.remaining_total_aud for bucket in buckets.values())
    any_matched = any(picked in lines for picked, lines in active_lines)
    opportunities: dict[RetailerId, MonthlyOpportunity] = {}
    trip_rates: dict[RetailerId, float] = {}
    single_store_rates: dict[RetailerId, float] = {}
    comparable_split = dict.fromkeys(enabled_stores, 0.0)

    for picked, lines in active_lines:
        for store, store_line in lines.items():
            comparable_split[store] += lines.get(picked, store_line)

    for store, voucher in vouchers.items():
        discount = discounts[store]
        subtotal = store_totals[store]
        bucket = buckets[store]
        savings = discount.savings(subtotal) if not voucher.used_this_period else 0.0
        discounted_total = subtotal - savings
        matched = store_matched_counts[store]
        below_threshold = (
            not voucher.used_this_period and round(subtotal, 2) < discount.min_basket_aud
        )
        opportunities[store] = MonthlyOpportunity(
            voucher=voucher,
            discount_pct=discount.monthly_discount_pct,
            min_basket_aud=discount.min_basket_aud,
            estimated_savings_aud=savings,
            store_basket_aud=subtotal,
            all_at_store_total_aud=round(discounted_total, 2) if matched else None,
            beats_split_by_aud=round(comparable_split[store] - discounted_total, 2)
            if matched
            else None,
            split_with_voucher_total_aud=(
                round(baseline_split - discount.savings(bucket.remaining_total_aud), 2)
                if any_matched and not voucher.used_this_period
                else None
            ),
            matched_items=matched,
            recommended=(
                not voucher.used_this_period
                and matched > 0
                and not below_threshold
                and savings > 0
                and round(savings, 2) >= discount.min_savings_aud
            ),
            below_threshold=below_threshold,
        )

        if voucher.applied_for_trip and not voucher.used_this_period:
            # Share one cap across remaining and bought lines so checking off an item
            # does not spend the voucher a second time.
            trip_subtotal = bucket.remaining_total_aud + bucket.bought_total_aud
            if trip_subtotal > 0:
                trip_rates[store] = discount.savings(trip_subtotal) / trip_subtotal
            if subtotal > 0:
                single_store_rates[store] = savings / subtotal
            store_totals[store] = discounted_total

    for store, bucket in buckets.items():
        factor = 1 - trip_rates.get(store, 0.0)
        bucket.remaining_total_aud *= factor
        bucket.bought_total_aud *= factor

    matched_stores = [store for store in enabled_stores if store_matched_counts[store] > 0]
    best = min(
        matched_stores,
        key=lambda store: (-store_matched_counts[store], store_totals[store]),
        default=None,
    )
    savings_aud: float | None = 0.0 if not active_lines else None
    if best is not None:
        comparable_trip_split = sum(
            lines[picked] * (1 - trip_rates.get(picked, 0.0))
            if picked in lines
            else lines[best] * (1 - single_store_rates.get(best, 0.0))
            for picked, lines in active_lines
            if best in lines
        )
        savings_aud = round(max(0.0, store_totals[best] - comparable_trip_split), 2)

    has_split_total = any_matched or not active_lines
    return picks, BasketSummary(
        split_total_aud=(
            round(sum(bucket.remaining_total_aud for bucket in buckets.values()), 2)
            if has_split_total
            else None
        ),
        store_totals_aud={
            store: round(total, 2) if store_matched_counts[store] or not active_lines else None
            for store, total in store_totals.items()
        },
        store_matched_counts=store_matched_counts,
        total_active_items=len(active_lines),
        unmatched_count=unmatched_count,
        best_single_store=best,
        best_single_store_complete=best is not None
        and store_matched_counts[best] == len(active_lines),
        potential_savings_aud=savings_aud,
        by_store_buckets=buckets,
        baseline_split_total_aud=round(baseline_split, 2) if has_split_total else None,
        monthly_opportunities=opportunities,
        trip_discount_rates=trip_rates,
        single_store_discount_rates=single_store_rates,
    )
