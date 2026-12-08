"""Tests for unit-price normalization, pack-size parsing, and product matching."""

from __future__ import annotations

import pytest

from custom_components.au_grocery_compare.matcher import (
    build_cross_store_query,
    normalize_query,
    normalize_unit_price,
    parse_pack_size,
    rank_candidates,
    rank_suggestions,
)
from custom_components.au_grocery_compare.models import ProductCandidate, RetailerId


def _candidate(
    retailer: RetailerId = RetailerId.WOOLWORTHS,
    product_id: str = "1",
    name: str = "Woolworths Full Cream Milk 2L",
    brand: str = "Woolworths",
    pack_size_text: str = "2L",
    price_aud: float = 3.10,
    unit_price_aud: float | None = 1.55,
    unit_measure: str | None = "L",
    unit_price_display: str = "$1.55 / 1L",
    in_stock: bool = True,
    on_special: bool = False,
    was_price_aud: float | None = None,
) -> ProductCandidate:
    return ProductCandidate(
        retailer=retailer,
        product_id=product_id,
        name=name,
        brand=brand,
        pack_size_text=pack_size_text,
        price_aud=price_aud,
        was_price_aud=was_price_aud,
        on_special=on_special,
        unit_price_aud=unit_price_aud,
        unit_measure=unit_measure,
        unit_price_display=unit_price_display,
        in_stock=in_stock,
        image_url=None,
        product_url=None,
        source="direct",
        fetched_at="2026-12-07T00:00:00+00:00",
    )


def test_normalize_query_strips_punctuation_and_extra_whitespace() -> None:
    """Queries normalize consistently for cache keys and pinning."""
    assert normalize_query("  Full-Cream   Milk, 2L! ") == "full cream milk 2l"
    assert normalize_query("Greek Yoghurt (1kg)") == "greek yoghurt 1kg"


@pytest.mark.parametrize(
    ("text", "expected_amount", "expected_unit"),
    [
        ("2L", 2.0, "L"),
        ("500 mL", 0.5, "L"),
        ("1.5 kg", 1.5, "kg"),
        ("250g", 0.25, "kg"),
        ("6 x 250mL", 1.5, "L"),
        ("4x125g", 0.5, "kg"),
        ("12 pack", 12.0, "ea"),
        ("18pk", 18.0, "ea"),
        ("240 sheets", 2.4, "100 sheets"),
    ],
)
def test_parse_pack_size(text: str, expected_amount: float, expected_unit: str) -> None:
    """Pack sizes parse into canonical units (kg, L, ea, 100 sheets)."""
    parsed = parse_pack_size(text)
    assert parsed is not None
    amount, unit = parsed
    assert unit == expected_unit
    assert amount == pytest.approx(expected_amount, rel=1e-4)


@pytest.mark.parametrize(
    ("unit_text", "price", "pack_text", "expected_price", "expected_unit"),
    [
        ("$0.80 / 100g", 4.00, "500g", 8.00, "kg"),
        ("$1.55 / 1L", 3.10, "2L", 1.55, "L"),
        ("$0.25 per 100mL", 1.50, "600mL", 2.50, "L"),
        ("$6.50 per 1kg", 6.50, "1kg", 6.50, "kg"),
        ("$0.50 / 1ea", 6.00, "12 pack", 0.50, "ea"),
        ("$0.45 / 100 sheets", 4.50, "1000 sheets", 0.45, "100 sheets"),
        (None, 3.10, "2L", 1.55, "L"),
        ("", 5.00, "500g", 10.00, "kg"),
        (None, 6.00, "12pk", 0.50, "ea"),
    ],
)
def test_normalize_unit_price(
    unit_text: str | None,
    price: float,
    pack_text: str | None,
    expected_price: float,
    expected_unit: str,
) -> None:
    """Retailer unit strings and fallback pack sizes normalize to canonical $/unit."""
    unit_price, unit_measure, display = normalize_unit_price(unit_text, price, pack_text)
    assert unit_measure == expected_unit
    assert unit_price == pytest.approx(expected_price, rel=1e-3)
    assert "$" in display


def test_rank_candidates_prefers_exact_size_and_in_stock() -> None:
    """Exact pack-size + token match + in-stock candidate beats unrelated or out-of-stock."""
    c_1l = _candidate(
        product_id="1L",
        name="Full Cream Milk 1L",
        pack_size_text="1L",
        price_aud=1.60,
        unit_price_aud=1.60,
    )
    c_2l_oos = _candidate(
        product_id="2L-OOS",
        name="Full Cream Milk 2L",
        pack_size_text="2L",
        price_aud=2.90,
        unit_price_aud=1.45,
        in_stock=False,
    )
    c_2l = _candidate(
        product_id="2L-OK",
        name="Full Cream Milk 2L",
        pack_size_text="2L",
        price_aud=3.10,
        unit_price_aud=1.55,
    )
    c_skim = _candidate(
        product_id="SKIM",
        name="Skim Milk 2L",
        pack_size_text="2L",
        price_aud=3.00,
        unit_price_aud=1.50,
    )

    best, top = rank_candidates(
        "full cream milk 2L",
        [c_1l, c_2l_oos, c_2l, c_skim],
        ranking_mode="unit_price",
        max_candidates=3,
    )
    assert best is not None
    assert best.product_id == "2L-OK"
    assert len(top) == 3
    assert top[0].product_id == "2L-OK"


def test_rank_candidates_tie_breaks_by_ranking_mode() -> None:
    """Equally relevant candidates tie-break by unit_price or pack_price per setting."""
    c_big = _candidate(
        product_id="BIG",
        name="Greek Yoghurt",
        pack_size_text="1kg",
        price_aud=6.00,
        unit_price_aud=6.00,
        unit_measure="kg",
    )
    c_small = _candidate(
        product_id="SMALL",
        name="Greek Yoghurt",
        pack_size_text="500g",
        price_aud=4.00,
        unit_price_aud=8.00,
        unit_measure="kg",
    )

    best_unit, _ = rank_candidates("greek yoghurt", [c_small, c_big], ranking_mode="unit_price")
    assert best_unit is not None
    assert best_unit.product_id == "BIG"

    best_pack, _ = rank_candidates("greek yoghurt", [c_small, c_big], ranking_mode="pack_price")
    assert best_pack is not None
    assert best_pack.product_id == "SMALL"


def test_rank_candidates_honors_pinned_live_and_snapshot_fallback() -> None:
    """Pinned product_id always wins; falls back to cached snapshot when temporarily absent."""
    c_cheap = _candidate(
        product_id="CHEAP", name="Full Cream Milk 2L", price_aud=3.00, unit_price_aud=1.50
    )
    c_brand = _candidate(
        product_id="BRAND",
        name="Dairy Farmers Full Cream Milk 2L",
        brand="Dairy Farmers",
        price_aud=4.50,
        unit_price_aud=2.25,
    )

    best, ranked = rank_candidates(
        "full cream milk 2L",
        [c_cheap, c_brand],
        pinned_product_id="BRAND",
    )
    assert best is not None
    assert best.product_id == "BRAND"
    assert ranked[0].product_id == "BRAND"

    # Now live results omit BRAND; snapshot should be returned as cache fallback
    best_snap, ranked_snap = rank_candidates(
        "full cream milk 2L",
        [c_cheap],
        pinned_product_id="BRAND",
        pinned_snapshot=c_brand,
    )
    assert best_snap is not None
    assert best_snap.product_id == "BRAND"
    assert best_snap.source == "cache"
    assert ranked_snap[0].product_id == "BRAND"


@pytest.mark.parametrize(
    ("typed", "retailer", "name", "brand", "pack_size", "expected"),
    [
        (
            "milk",
            RetailerId.ALDI,
            "Farmdale Full Cream Milk 2L",
            "Farmdale",
            "2 l",
            "Full Cream Milk 2L",
        ),
        (
            "eggs",
            RetailerId.COLES,
            "Coles Free Range Eggs 12 Pack 700g",
            "Coles",
            "700g",
            "Free Range Eggs 700g",
        ),
        (
            "bread",
            RetailerId.ALDI,
            "Bakers Life White Sandwich Sliced Bread 650g",
            "Bakers Life",
            "650 g",
            "White Sandwich Sliced Bread 650g",
        ),
        (
            "vegemite",
            RetailerId.COLES,
            "Vegemite Yeast Extract 380g",
            "Vegemite",
            "380g",
            "Vegemite Yeast Extract 380g",
        ),
        (
            "a2 milk",
            RetailerId.COLES,
            "a2 Milk Full Cream Milk 2L",
            "a2 Milk",
            "2L",
            "a2 Milk Full Cream Milk 2L",
        ),
        (
            None,
            RetailerId.ALDI,
            "Farmdale Full Cream Milk",
            "Farmdale",
            "2 l",
            "Full Cream Milk 2L",
        ),
    ],
)
def test_build_cross_store_query_strips_private_labels_and_keeps_requested_brands(
    typed: str | None,
    retailer: RetailerId,
    name: str,
    brand: str,
    pack_size: str,
    expected: str,
) -> None:
    """Private-label brands and redundant count qualifiers are stripped while keeping pack sizes."""
    cand = _candidate(retailer=retailer, name=name, brand=brand, pack_size_text=pack_size)
    assert build_cross_store_query(typed, cand) == expected


def test_rank_suggestions_never_compares_incompatible_units_egg_nog_vs_eggs() -> None:
    """Egg Nog ($5.89/L) must not outrank real Eggs ($7.10+/kg) on 'egg'."""
    candidates = [
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="egg-cage",
            name="Lodge Farms Cage Eggs 700g",
            brand="Lodge Farms",
            pack_size_text="700g",
            price_aud=5.00,
            unit_price_aud=7.10,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="eggnog",
            name="Pauls Egg Nog 1L",
            brand="Pauls",
            pack_size_text="1L",
            price_aud=5.89,
            unit_price_aud=5.89,
            unit_measure="L",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="egg-fr",
            name="Lodge Farms Free Range Eggs 700g",
            brand="Lodge Farms",
            pack_size_text="700g",
            price_aud=6.19,
            unit_price_aud=8.80,
            unit_measure="kg",
        ),
    ]
    ranked = rank_suggestions("egg", candidates, "unit_price", limit=3)
    assert [c.product_id for c in ranked[:2]] == ["egg-cage", "egg-fr"]
    assert ranked[-1].product_id == "eggnog"


def test_rank_suggestions_preserves_relevance_full_cream_beats_cheap_soy_milk() -> None:
    """Native search relevance prevents a lower-ranked cheap soy milk from jumping to #1."""
    candidates = [
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="fc2l",
            name="Farmdale Full Cream Milk 2L",
            brand="Farmdale",
            pack_size_text="2L",
            price_aud=3.39,
            unit_price_aud=1.70,
            unit_measure="L",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="lt2l",
            name="Farmdale Light Milk 2L",
            brand="Farmdale",
            pack_size_text="2L",
            price_aud=3.39,
            unit_price_aud=1.70,
            unit_measure="L",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="choc",
            name="Choceur Milk Chocolate 168g",
            brand="Choceur",
            pack_size_text="168g",
            price_aud=3.49,
            unit_price_aud=20.80,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="frother",
            name="Expressi Milk Frother",
            brand="Expressi",
            pack_size_text="",
            price_aud=31.99,
            unit_price_aud=None,
            unit_measure=None,
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="soy",
            name="Inner Goodness Regular Soy Milk 1L",
            brand="Inner Goodness",
            pack_size_text="1L",
            price_aud=1.59,
            unit_price_aud=1.59,
            unit_measure="L",
        ),
    ]
    ranked = rank_suggestions("milk", candidates, "unit_price", limit=5)
    assert ranked[0].product_id == "fc2l"
    assert ranked[-1].product_id in {"choc", "frother"}


def test_rank_suggestions_interleaves_stores_and_demotes_bread_and_butter_pickles() -> None:
    """Bread suggestions balance ALDI & Coles evenly and rank loaves ahead of pickles."""
    aldi_items = [
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="a-pickles",
            name="Deli Originals Bread & Butter Pickles 500g",
            brand="Deli Originals",
            pack_size_text="500g",
            price_aud=2.49,
            unit_price_aud=4.98,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="a-white",
            name="Bakers Life White Sandwich Sliced Bread 650g",
            brand="Bakers Life",
            pack_size_text="650g",
            price_aud=2.39,
            unit_price_aud=3.70,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="a-multi",
            name="Bakers Life Multigrain Sandwich Sliced Bread 650g",
            brand="Bakers Life",
            pack_size_text="650g",
            price_aud=2.79,
            unit_price_aud=4.30,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="a-whole",
            name="Bakers Life Wholemeal Sandwich Sliced Bread 650g",
            brand="Bakers Life",
            pack_size_text="650g",
            price_aud=2.79,
            unit_price_aud=4.30,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.ALDI,
            product_id="a-toast",
            name="Bakers Life White Toast Sliced Bread 650g",
            brand="Bakers Life",
            pack_size_text="650g",
            price_aud=2.79,
            unit_price_aud=4.30,
            unit_measure="kg",
        ),
    ]
    coles_items = [
        _candidate(
            retailer=RetailerId.COLES,
            product_id="c-vienna",
            name="Coles Stone Baked By Laurent White Sourdough Vienna 1 Each",
            brand="Coles",
            pack_size_text="1 Each",
            price_aud=4.50,
            unit_price_aud=4.50,
            unit_measure="ea",
        ),
        _candidate(
            retailer=RetailerId.COLES,
            product_id="c-white",
            name="Coles White Sandwich Bread 700g",
            brand="Coles",
            pack_size_text="700g",
            price_aud=2.70,
            unit_price_aud=3.86,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.COLES,
            product_id="c-multi",
            name="Coles Multigrain Bread 700g",
            brand="Coles",
            pack_size_text="700g",
            price_aud=2.90,
            unit_price_aud=4.14,
            unit_measure="kg",
        ),
        _candidate(
            retailer=RetailerId.COLES,
            product_id="c-scroll",
            name="Coles Bakery Cheesy Vegemite Scrolls 4 Pack",
            brand="Coles Bakery",
            pack_size_text="4 Pack",
            price_aud=5.50,
            unit_price_aud=1.38,
            unit_measure="ea",
        ),
    ]
    ranked = rank_suggestions("bread", aldi_items + coles_items, "unit_price", limit=8)
    aldi_ranked = [c for c in ranked if c.retailer == RetailerId.ALDI]
    coles_ranked = [c for c in ranked if c.retailer == RetailerId.COLES]
    assert len(aldi_ranked) == 4
    assert len(coles_ranked) == 4
    # Real sliced bread beats Bread & Butter Pickles at ALDI
    assert aldi_ranked[0].product_id == "a-white"
    assert "a-pickles" not in [c.product_id for c in aldi_ranked[:3]]
    # Incompatible $1.38/ea scroll does NOT outrank Coles real bread ($3.86/kg)
    assert coles_ranked[0].product_id == "c-white"
