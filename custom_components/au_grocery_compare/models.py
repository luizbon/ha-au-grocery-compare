"""Data models for AU Grocery Compare."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any


class RetailerId(StrEnum):
    """Supported Australian supermarket chains."""

    WOOLWORTHS = "woolworths"
    COLES = "coles"
    ALDI = "aldi"


ALL_RETAILERS: tuple[RetailerId, ...] = (
    RetailerId.WOOLWORTHS,
    RetailerId.COLES,
    RetailerId.ALDI,
)


@dataclass(slots=True)
class ProductCandidate:
    """Normalized product match candidate from a single retailer."""

    retailer: RetailerId
    product_id: str
    name: str
    brand: str
    pack_size_text: str
    price_aud: float
    was_price_aud: float | None = None
    on_special: bool = False
    unit_price_aud: float | None = None
    unit_measure: str | None = None
    unit_price_display: str = ""
    in_stock: bool = True
    image_url: str | None = None
    product_url: str | None = None
    source: str = "direct"  # direct | byo | cache
    fetched_at: str = ""

    def as_cached(self) -> ProductCandidate:
        """Return a copy marked as coming from cache."""
        return replace(self, source="cache")

    def to_dict(self) -> dict[str, Any]:
        """Serialize candidate to JSON-safe dictionary."""
        return {
            "retailer": str(self.retailer),
            "product_id": self.product_id,
            "name": self.name,
            "brand": self.brand,
            "pack_size_text": self.pack_size_text,
            "price_aud": round(float(self.price_aud), 2),
            "was_price_aud": round(float(self.was_price_aud), 2)
            if self.was_price_aud is not None
            else None,
            "on_special": bool(self.on_special),
            "unit_price_aud": round(float(self.unit_price_aud), 4)
            if self.unit_price_aud is not None
            else None,
            "unit_measure": self.unit_measure,
            "unit_price_display": self.unit_price_display,
            "in_stock": bool(self.in_stock),
            "image_url": self.image_url,
            "product_url": self.product_url,
            "source": self.source,
            "fetched_at": self.fetched_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProductCandidate:
        """Deserialize candidate from dictionary."""
        return cls(
            retailer=RetailerId(data["retailer"]),
            product_id=str(data["product_id"]),
            name=str(data.get("name", "")),
            brand=str(data.get("brand", "")),
            pack_size_text=str(data.get("pack_size_text", "")),
            price_aud=float(data["price_aud"]),
            was_price_aud=float(data["was_price_aud"])
            if data.get("was_price_aud") is not None
            else None,
            on_special=bool(data.get("on_special", False)),
            unit_price_aud=float(data["unit_price_aud"])
            if data.get("unit_price_aud") is not None
            else None,
            unit_measure=data.get("unit_measure"),
            unit_price_display=str(data.get("unit_price_display", "")),
            in_stock=bool(data.get("in_stock", True)),
            image_url=data.get("image_url"),
            product_url=data.get("product_url"),
            source=str(data.get("source", "direct")),
            fetched_at=str(data.get("fetched_at", "")),
        )


@dataclass(slots=True)
class PinnedMatch:
    """User-pinned SKU preferences for a normalized grocery query."""

    normalized_query: str
    pinned_ids: dict[RetailerId, str] = field(default_factory=dict)
    snapshots: dict[RetailerId, ProductCandidate] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize pinned match to JSON-safe dictionary."""
        return {
            "normalized_query": self.normalized_query,
            "pinned_ids": {str(k): v for k, v in self.pinned_ids.items()},
            "snapshots": {str(k): v.to_dict() for k, v in self.snapshots.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PinnedMatch:
        """Deserialize pinned match from dictionary."""
        return cls(
            normalized_query=str(data["normalized_query"]),
            pinned_ids={RetailerId(k): str(v) for k, v in data.get("pinned_ids", {}).items()},
            snapshots={
                RetailerId(k): ProductCandidate.from_dict(v)
                for k, v in data.get("snapshots", {}).items()
            },
        )


@dataclass(slots=True)
class GroceryItem:
    """A single shopping list item with matched retailer candidates."""

    uid: str
    name: str
    normalized_query: str
    quantity: int = 1
    bought: bool = False
    bought_at: str | None = None
    bought_store: RetailerId | None = None
    matches: dict[RetailerId, ProductCandidate] = field(default_factory=dict)
    candidates: dict[RetailerId, list[ProductCandidate]] = field(default_factory=dict)
    pinned: dict[RetailerId, str] = field(default_factory=dict)
    selected_store: RetailerId | None = None
    manual_store_override: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize item to JSON-safe dictionary."""
        return {
            "uid": self.uid,
            "name": self.name,
            "normalized_query": self.normalized_query,
            "quantity": int(self.quantity),
            "bought": bool(self.bought),
            "bought_at": self.bought_at,
            "bought_store": str(self.bought_store) if self.bought_store else None,
            "matches": {str(k): v.to_dict() for k, v in self.matches.items()},
            "candidates": {str(k): [c.to_dict() for c in v] for k, v in self.candidates.items()},
            "pinned": {str(k): v for k, v in self.pinned.items()},
            "selected_store": str(self.selected_store) if self.selected_store else None,
            "manual_store_override": bool(self.manual_store_override),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GroceryItem:
        """Deserialize item from dictionary."""
        bought_store_raw = data.get("bought_store")
        selected_store_raw = data.get("selected_store")
        return cls(
            uid=str(data["uid"]),
            name=str(data["name"]),
            normalized_query=str(data["normalized_query"]),
            quantity=max(1, int(data.get("quantity", 1))),
            bought=bool(data.get("bought", False)),
            bought_at=data.get("bought_at"),
            bought_store=RetailerId(bought_store_raw) if bought_store_raw else None,
            matches={
                RetailerId(k): ProductCandidate.from_dict(v)
                for k, v in data.get("matches", {}).items()
            },
            candidates={
                RetailerId(k): [ProductCandidate.from_dict(c) for c in v]
                for k, v in data.get("candidates", {}).items()
            },
            pinned={RetailerId(k): str(v) for k, v in data.get("pinned", {}).items()},
            selected_store=RetailerId(selected_store_raw) if selected_store_raw else None,
            manual_store_override=bool(data.get("manual_store_override", False)),
        )


@dataclass(slots=True)
class ProviderHealth:
    """Health and freshness summary for one retailer provider."""

    retailer: RetailerId
    status: str = "ok"  # ok | cached | rate_limited | blocked | disabled | error
    last_success_at: str | None = None
    last_error: str | None = None
    source: str = "direct"  # direct | byo
    pricing_scope: str = "postcode"  # postcode | national

    def to_dict(self) -> dict[str, Any]:
        """Serialize provider health (never includes credentials)."""
        return {
            "retailer": str(self.retailer),
            "status": self.status,
            "last_success_at": self.last_success_at,
            "last_error": self.last_error,
            "source": self.source,
            "pricing_scope": self.pricing_scope,
        }


@dataclass(slots=True)
class StoreBucketMetrics:
    """In-store shopping progress metrics for one store."""

    remaining_count: int = 0
    bought_count: int = 0
    remaining_total_aud: float = 0.0
    bought_total_aud: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize store bucket metrics."""
        return {
            "remaining_count": self.remaining_count,
            "bought_count": self.bought_count,
            "remaining_total_aud": round(self.remaining_total_aud, 2),
            "bought_total_aud": round(self.bought_total_aud, 2),
        }


@dataclass(slots=True)
class BasketSummary:
    """Aggregated basket totals, savings, and per-store shopping metrics."""

    split_total_aud: float | None = 0.0
    store_totals_aud: dict[RetailerId, float | None] = field(default_factory=dict)
    store_matched_counts: dict[RetailerId, int] = field(default_factory=dict)
    total_active_items: int = 0
    unmatched_count: int = 0
    best_single_store: RetailerId | None = None
    best_single_store_complete: bool = False
    potential_savings_aud: float | None = 0.0
    by_store_buckets: dict[RetailerId, StoreBucketMetrics] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize basket summary to JSON-safe dictionary."""
        return {
            "split_total_aud": round(self.split_total_aud, 2)
            if self.split_total_aud is not None
            else None,
            "store_totals_aud": {
                str(k): (round(v, 2) if v is not None else None)
                for k, v in self.store_totals_aud.items()
            },
            "store_matched_counts": {str(k): v for k, v in self.store_matched_counts.items()},
            "total_active_items": self.total_active_items,
            "unmatched_count": self.unmatched_count,
            "best_single_store": str(self.best_single_store) if self.best_single_store else None,
            "best_single_store_complete": self.best_single_store_complete,
            "potential_savings_aud": round(self.potential_savings_aud, 2)
            if self.potential_savings_aud is not None
            else None,
            "by_store_buckets": {str(k): v.to_dict() for k, v in self.by_store_buckets.items()},
        }
