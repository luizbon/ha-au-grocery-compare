"""Pure logic tests: deal detection, watch matching and price history."""

from __future__ import annotations

from datetime import date

import pytest

from custom_components.au_grocery_compare.deals import (
    WatchEntry,
    WatchState,
    detect_deal,
    evaluate_watch,
)
from custom_components.au_grocery_compare.history import PriceHistory
from custom_components.au_grocery_compare.models import ProductCandidate, RetailerId


def cand(
    price: float,
    was: float | None = None,
    *,
    pid: str = "p1",
    name: str = "Cadbury Dairy Milk Chocolate 180g",
    promo: str = "",
    retailer: RetailerId = RetailerId.COLES,
    in_stock: bool = True,
    ends: str | None = None,
) -> ProductCandidate:
    return ProductCandidate(
        retailer=retailer,
        product_id=pid,
        name=name,
        brand="Cadbury",
        pack_size_text="180g",
        price_aud=price,
        was_price_aud=was,
        on_special=was is not None,
        in_stock=in_stock,
        promo_text=promo,
        promo_ends_at=ends,
    )


def test_half_price_is_detected_with_saving_and_end_date() -> None:
    deal = detect_deal(cand(3.0, 6.0, ends="2026-12-20"), 50)
    assert deal is not None
    assert (deal.kind, deal.percent_off, deal.saving_aud, deal.ends_at) == (
        "half_price",
        50.0,
        3.0,
        "2026-12-20",
    )


def test_rounded_shelf_prices_still_count_as_half_price() -> None:
    deal = detect_deal(cand(3.1, 6.2), 40)
    assert deal is not None and deal.kind == "half_price"


def test_smaller_discount_needs_a_lower_threshold() -> None:
    assert detect_deal(cand(4.0, 5.0), 50) is None
    deal = detect_deal(cand(4.0, 5.0), 20)
    assert deal is not None and deal.kind == "discount" and deal.percent_off == 20.0


def test_multibuy_price_each_is_compared_with_the_regular_price() -> None:
    deal = detect_deal(cand(5.0, None, promo="Any 2 for $6"), 40)
    assert deal is not None
    assert (deal.kind, deal.price_aud, deal.multibuy_qty, deal.multibuy_total_aud) == (
        "multibuy",
        3.0,
        2,
        6.0,
    )
    assert deal.percent_off == 40.0
    assert detect_deal(cand(5.0, None, promo="2 for $9"), 40) is None


@pytest.mark.parametrize(
    "candidate",
    [cand(5.0), cand(3.0, 6.0, in_stock=False), cand(6.0, 5.0)],
)
def test_no_deal_without_a_real_markdown(candidate: ProductCandidate) -> None:
    assert detect_deal(candidate, 10) is None


def test_product_watch_only_matches_its_product() -> None:
    watch = WatchEntry("w1", "Dairy Milk", RetailerId.COLES, "dairy milk", product_id="p1")
    pool = [cand(3.0, 6.0, pid="p2"), cand(5.5, pid="p1")]
    candidate, deal = evaluate_watch(watch, pool, min_percent=50, max_candidates=5)
    assert candidate is not None and candidate.product_id == "p1" and deal is None


def test_term_watch_picks_the_best_deal_among_matches() -> None:
    watch = WatchEntry("w1", "Dairy Milk", RetailerId.COLES, "cadbury dairy milk")
    pool = [cand(5.0, 6.0, pid="a"), cand(3.0, 6.0, pid="b"), cand(2.0, 2.0, pid="c")]
    candidate, deal = evaluate_watch(watch, pool, min_percent=15, max_candidates=5)
    assert candidate is not None and candidate.product_id == "b"
    assert deal is not None and deal.percent_off == 50.0


def test_watch_ignores_other_stores_and_empty_pools() -> None:
    watch = WatchEntry("w1", "Milk", RetailerId.COLES, "milk")
    other = cand(3.0, 6.0, retailer=RetailerId.WOOLWORTHS)
    assert evaluate_watch(watch, [other], min_percent=50, max_candidates=5) == (None, None)


def test_state_roundtrip_and_deal_key() -> None:
    candidate = cand(3.0, 6.0)
    state = WatchState("t", candidate, detect_deal(candidate, 50), "k")
    restored = WatchState.from_dict(state.to_dict())
    assert restored.deal_key == state.deal_key == "p1:3.0:6.0:"
    assert WatchState().deal_key is None
    watch = WatchEntry("w", "Milk", RetailerId.COLES, "milk", "p1", "now")
    assert WatchEntry.from_dict(watch.to_dict()) == watch


def test_watch_key_ignores_case_for_search_terms() -> None:
    a = WatchEntry("1", "Milk", RetailerId.COLES, "Full Cream Milk")
    b = WatchEntry("2", "Milk", RetailerId.COLES, "full cream milk")
    assert a.key == b.key


def test_history_summary_reports_lowest_typical_current_and_last_deal() -> None:
    history = PriceHistory()
    for day, price, was in [(1, 6.0, None), (2, 6.0, None), (3, 3.0, 6.0), (4, 5.5, None)]:
        history.record(cand(price, was), date(2026, 12, day))
    summary = history.summary("coles", "p1")
    assert summary == {
        "lowest": 3.0,
        "typical": 5.75,
        "current": 5.5,
        "last_deal": "2026-12-03",
        "since": "2026-12-01",
        "series": [6.0, 6.0, 3.0, 5.5],
    }


def test_history_needs_two_points_and_replaces_same_day_readings() -> None:
    history = PriceHistory()
    history.record(cand(6.0), date(2026, 12, 1))
    history.record(cand(5.0), date(2026, 12, 1))
    assert history.summary("coles", "p1") is None
    history.record(cand(4.0), date(2026, 12, 2))
    assert history.summary("coles", "p1")["series"] == [5.0, 4.0]


def test_history_prunes_old_points_and_caps_products(monkeypatch: pytest.MonkeyPatch) -> None:
    history = PriceHistory()
    history.record(cand(6.0), date(2025, 1, 1))
    history.record(cand(5.0), date(2026, 12, 1))
    history.prune(date(2026, 12, 13), 12)
    assert len(history.to_dict()["coles:p1"]["points"]) == 1
    history.record(cand(5.0, pid="old"), date(2020, 1, 1))
    history.prune(date(2026, 12, 13), 12)
    assert len(history) == 1

    monkeypatch.setattr("custom_components.au_grocery_compare.history.HISTORY_MAX_PRODUCTS", 2)
    many = PriceHistory()
    for index in range(4):
        many.record(cand(5.0, pid=f"p{index}"), date(2026, 12, 1 + index))
    many.prune(date(2026, 12, 13), 12)
    assert sorted(many.to_dict()) == ["coles:p2", "coles:p3"]


def test_history_downsamples_long_series_and_survives_bad_storage() -> None:
    history = PriceHistory()
    for day in range(1, 29):
        for month in (10, 11, 12):
            history.record(cand(5.0 + day / 10), date(2026, month, day))
    assert len(history.summary("coles", "p1")["series"]) == 60
    assert len(PriceHistory.from_dict({"x": "bad", "y": {"points": []}})) == 1
    assert len(PriceHistory.from_dict("junk")) == 0
