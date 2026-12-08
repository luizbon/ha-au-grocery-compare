"""Tests for persistent storage, pin retention, and bounded LRU price cache."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeassistant.core import HomeAssistant

from custom_components.au_grocery_compare.models import (
    GroceryItem,
    ProductCandidate,
    RetailerId,
)
from custom_components.au_grocery_compare.storage import GroceryStore


def _cand(
    product_id: str = "101", retailer: RetailerId = RetailerId.WOOLWORTHS
) -> ProductCandidate:
    return ProductCandidate(
        retailer=retailer,
        product_id=product_id,
        name="Full Cream Milk 2L",
        brand="Dairy Brand",
        pack_size_text="2L",
        price_aud=3.10,
        was_price_aud=3.50,
        on_special=True,
        unit_price_aud=1.55,
        unit_measure="L",
        unit_price_display="$1.55 / L",
        in_stock=True,
        image_url="https://example.com/milk.jpg",
        product_url="https://example.com/milk",
        source="direct",
        fetched_at=datetime.now(UTC).isoformat(),
    )


async def test_storage_round_trip_and_pin_persistence_after_clear_bought(
    hass: HomeAssistant,
) -> None:
    """Clearing bought items removes bought entries while preserving pinned SKU mappings."""
    store = GroceryStore(hass, "entry_1")
    await store.async_load()

    milk_cand = _cand("w-milk-2l", RetailerId.WOOLWORTHS)
    item_bought = GroceryItem(
        uid="u1",
        name="Full Cream Milk 2L",
        normalized_query="full cream milk 2l",
        quantity=1,
        bought=True,
        bought_store=RetailerId.WOOLWORTHS,
        matches={RetailerId.WOOLWORTHS: milk_cand},
        pinned={RetailerId.WOOLWORTHS: "w-milk-2l"},
    )
    item_active = GroceryItem(
        uid="u2",
        name="Free Range Eggs 12pk",
        normalized_query="free range eggs 12pk",
        quantity=1,
        bought=False,
    )
    store.upsert_item(item_bought)
    store.upsert_item(item_active)
    store.pin_match("full cream milk 2l", RetailerId.WOOLWORTHS, milk_cand)
    await store.async_save()

    removed = store.clear_bought()
    assert removed == 1
    assert [i.uid for i in store.items] == ["u2"]

    # Pin must survive clear_bought AND full reload from disk
    await store.async_save()
    reloaded = GroceryStore(hass, "entry_1")
    await reloaded.async_load()
    assert [i.uid for i in reloaded.items] == ["u2"]
    pinned = reloaded.get_pinned("full cream milk 2l")
    assert pinned is not None
    assert pinned.pinned_ids[RetailerId.WOOLWORTHS] == "w-milk-2l"
    assert pinned.snapshots[RetailerId.WOOLWORTHS].product_id == "w-milk-2l"


async def test_storage_clear_bought_single_store_only(hass: HomeAssistant) -> None:
    """clear_bought(store) only removes bought items for that store."""
    store = GroceryStore(hass, "entry_2")
    await store.async_load()

    store.upsert_item(
        GroceryItem(
            uid="w1",
            name="Milk",
            normalized_query="milk",
            bought=True,
            bought_store=RetailerId.WOOLWORTHS,
        )
    )
    store.upsert_item(
        GroceryItem(
            uid="c1",
            name="Bread",
            normalized_query="bread",
            bought=True,
            bought_store=RetailerId.COLES,
        )
    )

    removed = store.clear_bought(RetailerId.WOOLWORTHS)
    assert removed == 1
    assert [i.uid for i in store.items] == ["c1"]


async def test_storage_cache_fresh_stale_expired_and_lru_eviction(hass: HomeAssistant) -> None:
    """Cache returns fresh within TTL, stale within stale_fallback_days, None beyond, and evicts LRU."""
    store = GroceryStore(hass, "entry_3", max_cache_entries=3)
    await store.async_load()

    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    store.set_cache(RetailerId.WOOLWORTHS, "2000", "milk", [_cand("1")], now=now)

    # Fresh at +2 hours (TTL=12h)
    cands, is_stale = store.get_cache(
        RetailerId.WOOLWORTHS,
        "2000",
        "milk",
        ttl_hours=12,
        stale_days=7,
        now=now + timedelta(hours=2),
    )
    assert cands is not None
    assert is_stale is False

    # Stale at +24 hours (within 7 days)
    cands_stale, is_stale = store.get_cache(
        RetailerId.WOOLWORTHS,
        "2000",
        "milk",
        ttl_hours=12,
        stale_days=7,
        now=now + timedelta(hours=24),
    )
    assert cands_stale is not None
    assert is_stale is True
    assert cands_stale[0].source == "cache"

    # Expired at +8 days
    cands_expired, _ = store.get_cache(
        RetailerId.WOOLWORTHS,
        "2000",
        "milk",
        ttl_hours=12,
        stale_days=7,
        now=now + timedelta(days=8),
    )
    assert cands_expired is None

    # LRU eviction with max_cache_entries=3
    store.set_cache(RetailerId.WOOLWORTHS, "2000", "q1", [_cand("1")], now=now)
    store.set_cache(RetailerId.WOOLWORTHS, "2000", "q2", [_cand("2")], now=now)
    store.set_cache(RetailerId.WOOLWORTHS, "2000", "q3", [_cand("3")], now=now)
    # Touch q1 so q2 becomes least recently used
    store.get_cache(RetailerId.WOOLWORTHS, "2000", "q1", ttl_hours=12, stale_days=7, now=now)
    store.set_cache(RetailerId.WOOLWORTHS, "2000", "q4", [_cand("4")], now=now)

    assert len(store.cache_keys) == 3
    q2_cands, _ = store.get_cache(
        RetailerId.WOOLWORTHS, "2000", "q2", ttl_hours=12, stale_days=7, now=now
    )
    assert q2_cands is None
    q1_cands, _ = store.get_cache(
        RetailerId.WOOLWORTHS, "2000", "q1", ttl_hours=12, stale_days=7, now=now
    )
    assert q1_cands is not None


async def test_storage_search_query_backwards_compatible_and_persisted(
    hass: HomeAssistant,
) -> None:
    """Legacy stored items without search_query default to name; custom search_query persists."""
    legacy = GroceryItem.from_dict(
        {
            "uid": "legacy1",
            "name": "Full Cream Milk 2L",
            "normalized_query": "full cream milk 2l",
        }
    )
    assert legacy.search_query == "Full Cream Milk 2L"

    store = GroceryStore(hass, "entry_search_query")
    await store.async_load()
    store.upsert_item(
        GroceryItem(
            uid="sq1",
            name="Farmdale Full Cream Milk 2L",
            search_query="Full Cream Milk 2L",
            normalized_query="full cream milk 2l",
        )
    )
    await store.async_save()

    reloaded = GroceryStore(hass, "entry_search_query")
    await reloaded.async_load()
    item = reloaded.get_item("sq1")
    assert item is not None
    assert item.name == "Farmdale Full Cream Milk 2L"
    assert item.search_query == "Full Cream Milk 2L"
    assert item.normalized_query == "full cream milk 2l"
