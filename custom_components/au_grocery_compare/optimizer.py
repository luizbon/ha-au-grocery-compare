"""Basket optimizer for AU Grocery Compare."""

from __future__ import annotations

from .const import RANKING_PACK_PRICE, RANKING_UNIT_PRICE
from .models import (
    BasketSummary,
    GroceryItem,
    ProductCandidate,
    RetailerId,
    StoreBucketMetrics,
)


def pick_best_store(
    item: GroceryItem,
    enabled_stores: list[RetailerId],
    ranking_mode: str = RANKING_UNIT_PRICE,
) -> RetailerId | None:
    """Choose the best retailer for an item, honoring manual store overrides."""
    if (
        item.selected_store is not None
        and item.selected_store in enabled_stores
        and (item.selected_store in item.matches or item.manual_store_override)
    ):
        return item.selected_store

    available: list[tuple[RetailerId, ProductCandidate]] = [
        (store, item.matches[store]) for store in enabled_stores if store in item.matches
    ]
    if not available:
        return None

    use_unit = False
    if ranking_mode != RANKING_PACK_PRICE:
        units = {
            cand.unit_measure
            for _, cand in available
            if cand.unit_price_aud is not None and cand.unit_measure
        }
        all_have_unit = all(
            cand.unit_price_aud is not None and cand.unit_measure for _, cand in available
        )
        use_unit = all_have_unit and len(units) == 1

    def sort_key(pair: tuple[RetailerId, ProductCandidate]) -> tuple[float, float, int]:
        store, cand = pair
        primary = (
            cand.unit_price_aud
            if (use_unit and cand.unit_price_aud is not None)
            else cand.price_aud
        )
        return (primary, cand.price_aud, enabled_stores.index(store))

    best_store, _ = min(available, key=sort_key)
    return best_store


def optimize_basket(
    items: list[GroceryItem],
    enabled_stores: list[RetailerId],
    ranking_mode: str = RANKING_UNIT_PRICE,
) -> tuple[dict[str, RetailerId | None], BasketSummary]:
    """Compute per-item winning store, split vs single-store totals, savings, and trolley metrics."""
    picks: dict[str, RetailerId | None] = {}
    store_totals: dict[RetailerId, float] = {store: 0.0 for store in enabled_stores}
    store_matched_counts: dict[RetailerId, int] = {store: 0 for store in enabled_stores}
    buckets: dict[RetailerId, StoreBucketMetrics] = {
        store: StoreBucketMetrics() for store in enabled_stores
    }

    split_total = 0.0
    total_active_items = 0
    unmatched_count = 0

    for item in items:
        qty = max(1, int(item.quantity))

        if item.bought:
            bought_store = item.bought_store or item.selected_store
            if bought_store is None:
                bought_store = pick_best_store(item, enabled_stores, ranking_mode)
            picks[item.uid] = bought_store
            if bought_store in buckets:
                buckets[bought_store].bought_count += 1
                cand = item.matches.get(bought_store)
                if cand is not None:
                    buckets[bought_store].bought_total_aud += cand.price_aud * qty
            continue

        total_active_items += 1
        picked = pick_best_store(item, enabled_stores, ranking_mode)
        picks[item.uid] = picked

        if picked is None:
            unmatched_count += 1
        else:
            cand = item.matches.get(picked)
            if cand is not None:
                item_total = cand.price_aud * qty
                split_total += item_total
                buckets[picked].remaining_count += 1
                buckets[picked].remaining_total_aud += item_total
            elif picked in buckets:
                buckets[picked].remaining_count += 1

        for store in enabled_stores:
            cand = item.matches.get(store)
            if cand is not None:
                store_matched_counts[store] += 1
                store_totals[store] += cand.price_aud * qty

    # Determine best comparable single store:
    # Prefer complete coverage across all active items; otherwise highest coverage among stores with >=1 match.
    best_single_store: RetailerId | None = None
    best_single_store_complete = False
    potential_savings = 0.0

    matched_stores = [s for s in enabled_stores if store_matched_counts[s] > 0]
    if matched_stores:
        max_coverage = max(store_matched_counts[s] for s in matched_stores)
        best_coverage_stores = [
            s for s in matched_stores if store_matched_counts[s] == max_coverage
        ]
        best_single_store = min(best_coverage_stores, key=lambda s: store_totals[s])
        best_single_store_complete = total_active_items > 0 and max_coverage == total_active_items

        # Compare split total against best_single_store ONLY across items matched by best_single_store
        comparable_split = 0.0
        for item in items:
            if item.bought:
                continue
            if best_single_store not in item.matches:
                continue
            picked = picks.get(item.uid)
            qty = max(1, int(item.quantity))
            if picked is not None and picked in item.matches:
                comparable_split += item.matches[picked].price_aud * qty
            else:
                comparable_split += item.matches[best_single_store].price_aud * qty

        potential_savings = max(0.0, store_totals[best_single_store] - comparable_split)

    final_split_total: float | None
    final_store_totals: dict[RetailerId, float | None]
    final_savings: float | None

    if total_active_items == 0:
        final_split_total = 0.0
        final_store_totals = {s: 0.0 for s in enabled_stores}
        final_savings = 0.0
    else:
        any_matched = unmatched_count < total_active_items and any(
            store_matched_counts[s] > 0 for s in enabled_stores
        )
        final_split_total = round(split_total, 2) if any_matched else None
        final_store_totals = {
            s: (round(store_totals[s], 2) if store_matched_counts[s] > 0 else None)
            for s in enabled_stores
        }
        final_savings = round(potential_savings, 2) if best_single_store is not None else None

    summary = BasketSummary(
        split_total_aud=final_split_total,
        store_totals_aud=final_store_totals,
        store_matched_counts=store_matched_counts,
        total_active_items=total_active_items,
        unmatched_count=unmatched_count,
        best_single_store=best_single_store,
        best_single_store_complete=best_single_store_complete,
        potential_savings_aud=final_savings,
        by_store_buckets={
            s: StoreBucketMetrics(
                remaining_count=b.remaining_count,
                bought_count=b.bought_count,
                remaining_total_aud=round(b.remaining_total_aud, 2),
                bought_total_aud=round(b.bought_total_aud, 2),
            )
            for s, b in buckets.items()
        },
    )
    return picks, summary
