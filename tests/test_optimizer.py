"""Tests for the AU Grocery Compare basket optimizer."""

from __future__ import annotations

from datetime import date

import pytest

from custom_components.au_grocery_compare.models import (
    GroceryItem,
    MonthlyVoucher,
    ProductCandidate,
    RetailerId,
    StoreDiscount,
    monthly_period,
)
from custom_components.au_grocery_compare.optimizer import (
    optimize_basket,
    pick_best_store,
)


def _cand(
    retailer: RetailerId,
    product_id: str,
    price_aud: float,
    unit_price_aud: float | None = None,
    unit_measure: str | None = "L",
    name: str = "Product",
) -> ProductCandidate:
    return ProductCandidate(
        retailer=retailer,
        product_id=product_id,
        name=name,
        brand="Brand",
        pack_size_text="2L",
        price_aud=price_aud,
        was_price_aud=None,
        on_special=False,
        unit_price_aud=unit_price_aud if unit_price_aud is not None else price_aud,
        unit_measure=unit_measure,
        unit_price_display="",
        in_stock=True,
        image_url=None,
        product_url=None,
        source="direct",
        fetched_at="2026-12-07T00:00:00+00:00",
    )


def test_pick_best_store_prefers_unit_price_when_units_match() -> None:
    """In unit_price mode, picks lowest canonical unit price when units match."""
    item = GroceryItem(
        uid="1",
        name="Greek yoghurt",
        normalized_query="greek yoghurt",
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w1", 4.00, 8.00, "kg"),
            RetailerId.COLES: _cand(RetailerId.COLES, "c1", 6.00, 6.00, "kg"),
        },
    )
    assert (
        pick_best_store(item, [RetailerId.WOOLWORTHS, RetailerId.COLES], ranking_mode="unit_price")
        == RetailerId.COLES
    )
    assert (
        pick_best_store(item, [RetailerId.WOOLWORTHS, RetailerId.COLES], ranking_mode="pack_price")
        == RetailerId.WOOLWORTHS
    )


def test_pick_best_store_falls_back_to_pack_price_when_units_differ() -> None:
    """When canonical unit measures differ across stores, falls back to pack price."""
    item = GroceryItem(
        uid="1",
        name="Eggs",
        normalized_query="eggs",
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w1", 5.50, 0.46, "ea"),
            RetailerId.COLES: _cand(RetailerId.COLES, "c1", 5.00, 7.14, "kg"),
        },
    )
    assert (
        pick_best_store(item, [RetailerId.WOOLWORTHS, RetailerId.COLES], ranking_mode="unit_price")
        == RetailerId.COLES
    )


def test_pick_best_store_honors_manual_override() -> None:
    """Manual selected_store override takes precedence over cheapest retailer."""
    item = GroceryItem(
        uid="1",
        name="Milk 2L",
        normalized_query="milk 2l",
        selected_store=RetailerId.WOOLWORTHS,
        manual_store_override=True,
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w1", 3.50, 1.75, "L"),
            RetailerId.ALDI: _cand(RetailerId.ALDI, "a1", 3.09, 1.55, "L"),
        },
    )
    assert (
        pick_best_store(item, [RetailerId.WOOLWORTHS, RetailerId.ALDI], ranking_mode="unit_price")
        == RetailerId.WOOLWORTHS
    )


def test_optimize_basket_totals_savings_and_partial_coverage() -> None:
    """Computes split total, single-store totals with quantities, and partial-coverage savings."""
    milk = GroceryItem(
        uid="milk",
        name="Full cream milk 2L",
        normalized_query="full cream milk 2l",
        quantity=2,
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w1", 3.10, 1.55, "L"),
            RetailerId.COLES: _cand(RetailerId.COLES, "c1", 3.20, 1.60, "L"),
            RetailerId.ALDI: _cand(RetailerId.ALDI, "a1", 3.00, 1.50, "L"),
        },
    )
    bread = GroceryItem(
        uid="bread",
        name="Sourdough bread",
        normalized_query="sourdough bread",
        quantity=1,
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w2", 5.50, 7.85, "kg"),
            RetailerId.COLES: _cand(RetailerId.COLES, "c2", 4.50, 6.43, "kg"),
            # ALDI not listed online
        },
    )
    unmatched = GroceryItem(
        uid="rare",
        name="Specialty spice",
        normalized_query="specialty spice",
        quantity=1,
        matches={},
    )

    picks, summary = optimize_basket(
        [milk, bread, unmatched],
        [RetailerId.WOOLWORTHS, RetailerId.COLES, RetailerId.ALDI],
        ranking_mode="unit_price",
    )

    assert picks["milk"] == RetailerId.ALDI
    assert picks["bread"] == RetailerId.COLES
    assert picks["rare"] is None

    # Split = 2 * 3.00 (ALDI) + 1 * 4.50 (Coles) = 10.50
    assert summary.split_total_aud == pytest.approx(10.50)
    # Single store totals
    assert summary.store_totals_aud[RetailerId.WOOLWORTHS] == pytest.approx(2 * 3.10 + 5.50)
    assert summary.store_totals_aud[RetailerId.COLES] == pytest.approx(2 * 3.20 + 4.50)
    assert summary.store_totals_aud[RetailerId.ALDI] == pytest.approx(2 * 3.00)

    assert summary.store_matched_counts[RetailerId.WOOLWORTHS] == 2
    assert summary.store_matched_counts[RetailerId.COLES] == 2
    assert summary.store_matched_counts[RetailerId.ALDI] == 1
    assert summary.total_active_items == 3
    assert summary.unmatched_count == 1

    # Cheapest highest-coverage single store is Coles ($10.90 vs Woolworths $11.70; ALDI only matched 1/2)
    assert summary.best_single_store == RetailerId.COLES
    assert summary.best_single_store_complete is False  # because unmatched item exists
    assert summary.potential_savings_aud == pytest.approx(10.90 - 10.50)


def test_optimize_basket_tracks_bought_and_remaining_store_metrics() -> None:
    """Bought items contribute to trolley totals and not remaining split totals."""
    bought_milk = GroceryItem(
        uid="milk",
        name="Milk 2L",
        normalized_query="milk 2l",
        quantity=2,
        bought=True,
        bought_store=RetailerId.WOOLWORTHS,
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w1", 3.10, 1.55, "L"),
            RetailerId.COLES: _cand(RetailerId.COLES, "c1", 3.00, 1.50, "L"),
        },
    )
    remaining_eggs = GroceryItem(
        uid="eggs",
        name="Eggs 12pk",
        normalized_query="eggs 12pk",
        quantity=1,
        bought=False,
        matches={
            RetailerId.WOOLWORTHS: _cand(RetailerId.WOOLWORTHS, "w2", 6.00, 0.50, "ea"),
            RetailerId.COLES: _cand(RetailerId.COLES, "c2", 6.50, 0.54, "ea"),
        },
    )

    _, summary = optimize_basket(
        [bought_milk, remaining_eggs],
        [RetailerId.WOOLWORTHS, RetailerId.COLES],
    )

    woolies = summary.by_store_buckets[RetailerId.WOOLWORTHS]
    assert woolies.bought_count == 1
    assert woolies.bought_total_aud == pytest.approx(6.20)
    assert woolies.remaining_count == 1
    assert woolies.remaining_total_aud == pytest.approx(6.00)
    assert summary.split_total_aud == pytest.approx(6.00)
    assert summary.total_active_items == 1


def test_optimize_basket_zero_matches_returns_none_totals_not_zero() -> None:
    """When active items exist with zero matches for a store or whole basket, totals are None (not 0.0)."""
    unmatched_only = [
        GroceryItem(uid="u1", name="Rare cheese", normalized_query="rare cheese", matches={}),
        GroceryItem(uid="u2", name="Truffle oil", normalized_query="truffle oil", matches={}),
    ]
    _, summary_all_none = optimize_basket(
        unmatched_only,
        [RetailerId.WOOLWORTHS, RetailerId.COLES, RetailerId.ALDI],
    )
    assert summary_all_none.total_active_items == 2
    assert summary_all_none.unmatched_count == 2
    assert summary_all_none.split_total_aud is None
    assert summary_all_none.potential_savings_aud is None
    assert summary_all_none.best_single_store is None
    for store in (RetailerId.WOOLWORTHS, RetailerId.COLES, RetailerId.ALDI):
        assert summary_all_none.store_totals_aud[store] is None

    # Partial: ALDI matched, Woolworths/Coles have 0 matches -> only Woolworths/Coles are None
    partial = [
        GroceryItem(
            uid="m1",
            name="Milk 2L",
            normalized_query="milk 2l",
            matches={RetailerId.ALDI: _cand(RetailerId.ALDI, "a1", 3.39, 1.70, "L")},
        )
    ]
    _, summary_partial = optimize_basket(
        partial,
        [RetailerId.WOOLWORTHS, RetailerId.COLES, RetailerId.ALDI],
    )
    assert summary_partial.split_total_aud == pytest.approx(3.39)
    assert summary_partial.store_totals_aud[RetailerId.ALDI] == pytest.approx(3.39)
    assert summary_partial.store_totals_aud[RetailerId.WOOLWORTHS] is None
    assert summary_partial.store_totals_aud[RetailerId.COLES] is None
    assert summary_partial.potential_savings_aud == pytest.approx(0.0)

    # Empty list -> 0.0 totals
    _, summary_empty = optimize_basket(
        [],
        [RetailerId.WOOLWORTHS, RetailerId.COLES, RetailerId.ALDI],
    )
    assert summary_empty.split_total_aud == pytest.approx(0.0)
    assert summary_empty.store_totals_aud[RetailerId.ALDI] == pytest.approx(0.0)
    assert summary_empty.potential_savings_aud == pytest.approx(0.0)


@pytest.mark.parametrize("ranking_mode", ["unit_price", "pack_price"])
def test_always_on_discount_reprices_existing_auto_assignment(ranking_mode: str) -> None:
    """A saved auto assignment can change after a discount, while a manual override survives."""
    coles, aldi = RetailerId.COLES, RetailerId.ALDI
    item = GroceryItem(
        uid="basket",
        name="Rice",
        normalized_query="rice",
        quantity=2,
        selected_store=aldi,
        matches={
            coles: _cand(coles, "c1", 10, 5, "kg"),
            aldi: _cand(aldi, "a1", 9.75, 4.875, "kg"),
        },
    )
    assert optimize_basket([item], [coles, aldi], ranking_mode)[0]["basket"] == aldi
    discounts = {coles: StoreDiscount(always_on_discount_pct=5)}
    picks, summary = optimize_basket([item], [coles, aldi], ranking_mode, discounts=discounts)
    assert picks["basket"] == coles
    assert summary.split_total_aud == 19
    assert summary.store_totals_aud == {coles: 19, aldi: 19.5}
    assert summary.by_store_buckets[coles].remaining_total_aud == 19
    payload = item.to_dict(discounts)["matches"]["coles"]
    assert payload["price_aud"] == 10
    assert payload["effective_price_aud"] == 9.5
    assert payload["effective_unit_price_aud"] == 4.75
    assert payload["applied_discount_pct"] == 5
    item.manual_store_override = True
    assert (
        optimize_basket([item], [coles, aldi], ranking_mode, discounts=discounts)[0]["basket"]
        == aldi
    )


@pytest.mark.parametrize(
    ("cap", "minimum", "minimum_savings", "savings", "recommended", "below"),
    [
        (12, 150, 10, 12, True, False),
        (0, 150, 10, 18, True, False),
        (12, 181, 10, 12, False, True),
        (12, 180, 12.01, 12, False, False),
        (12, 180, 12, 12, True, False),
    ],
)
def test_monthly_opportunity_estimates(
    cap, minimum, minimum_savings, savings, recommended, below
) -> None:
    """Apply the voucher after the always-on discount and compare equal coverage."""
    coles, aldi = RetailerId.COLES, RetailerId.ALDI
    items = [
        GroceryItem(
            uid="rice",
            name="Rice",
            normalized_query="rice",
            matches={coles: _cand(coles, "c1", 100), aldi: _cand(aldi, "a1", 80)},
        ),
        GroceryItem(
            uid="oil", name="Oil", normalized_query="oil", matches={coles: _cand(coles, "c2", 100)}
        ),
        GroceryItem(
            uid="milk", name="Milk", normalized_query="milk", matches={aldi: _cand(aldi, "a2", 20)}
        ),
    ]
    discounts = {
        coles: StoreDiscount(
            always_on_discount_pct=10,
            monthly_discount_pct=10,
            cap_aud=cap,
            min_basket_aud=minimum,
            min_savings_aud=minimum_savings,
        )
    }
    _, summary = optimize_basket(
        items,
        [coles, aldi],
        discounts=discounts,
        vouchers={coles: MonthlyVoucher(False, False, "2026-12-01")},
    )
    opportunity = summary.monthly_opportunities[coles]
    assert summary.split_total_aud == 190
    assert opportunity.store_basket_aud == 180
    assert opportunity.estimated_savings_aud == savings
    assert opportunity.all_at_store_total_aud == 180 - savings
    assert opportunity.beats_split_by_aud == 170 - (180 - savings)
    assert opportunity.split_with_voucher_total_aud == 181
    assert opportunity.matched_items == 2
    assert opportunity.recommended is recommended
    assert opportunity.below_threshold is below


def test_trip_shares_one_cap_between_bought_and_remaining() -> None:
    """Checking off an item does not apply a second monthly cap to the trip."""
    coles = RetailerId.COLES
    items = [
        GroceryItem(
            uid=uid, name=uid, normalized_query=uid, matches={coles: _cand(coles, uid, 100)}
        )
        for uid in ("bread", "milk")
    ]
    discounts = {
        coles: StoreDiscount(always_on_discount_pct=10, monthly_discount_pct=20, cap_aud=20)
    }
    vouchers = {coles: MonthlyVoucher(False, True, "2026-12-01")}
    _, summary = optimize_basket(items, [coles], discounts=discounts, vouchers=vouchers)
    assert summary.split_total_aud == 160
    assert summary.store_totals_aud[coles] == 160
    items[0].bought = True
    items[0].bought_store = coles
    _, summary = optimize_basket(items, [coles], discounts=discounts, vouchers=vouchers)
    assert summary.split_total_aud == 80
    assert summary.by_store_buckets[coles].bought_total_aud == 80
    assert summary.store_totals_aud[coles] == 72
    assert summary.trip_discount_rates[coles] == pytest.approx(20 / 180)
    assert summary.single_store_discount_rates[coles] == 0.2


@pytest.mark.parametrize(
    ("today", "day", "period", "next_reset"),
    [
        ("2026-12-31", 1, "2026-12-01", "2027-01-01"),
        ("2027-01-01", 28, "2026-12-28", "2027-01-28"),
        ("2027-02-28", 28, "2027-02-28", "2027-03-28"),
        ("2028-02-29", 28, "2028-02-28", "2028-03-28"),
    ],
)
def test_monthly_period_spans_short_months_and_year_end(today, day, period, next_reset) -> None:
    """Reset dates work at month and year boundaries."""
    assert monthly_period(date.fromisoformat(today), day) == (period, next_reset)
