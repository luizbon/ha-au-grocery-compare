"""Data models for AU Grocery Compare."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import StrEnum
from typing import Any


class RetailerId(StrEnum):
    """Supported Australian supermarket chains."""

    WOOLWORTHS = "woolworths"
    COLES = "coles"
    ALDI = "aldi"
    AMAZON = "amazon"


ALL_RETAILERS: tuple[RetailerId, ...] = (
    RetailerId.WOOLWORTHS,
    RetailerId.COLES,
    RetailerId.ALDI,
    RetailerId.AMAZON,
)


@dataclass(frozen=True, slots=True)
class StoreDiscount:
    """Optional store discounts and monthly recommendation settings."""

    always_on_discount_pct: float = 0.0
    monthly_discount_pct: float = 0.0
    cap_aud: float = 50.0
    min_basket_aud: float = 150.0
    min_savings_aud: float = 10.0
    reset_day: int = 1

    def savings(self, subtotal: float) -> float:
        """Apply the monthly percentage to the subtotal after always-on discounts."""
        discount = subtotal * self.monthly_discount_pct / 100
        return min(discount, self.cap_aud) if self.cap_aud > 0 else discount


def monthly_period(today: date, reset_day: int) -> tuple[str, str]:
    """Return the current period key and the next local reset date."""
    this_reset = today.replace(day=reset_day)
    if today < this_reset:
        previous_month = this_reset.replace(day=1) - timedelta(days=1)
        return previous_month.replace(day=reset_day).isoformat(), this_reset.isoformat()
    next_month = today.replace(day=28) + timedelta(days=4)
    return this_reset.isoformat(), next_month.replace(day=reset_day).isoformat()


@dataclass(frozen=True, slots=True)
class MonthlyVoucher:
    """Current availability and trip selection for a configured store."""

    used_this_period: bool
    applied_for_trip: bool
    resets_on: str


@dataclass(frozen=True, slots=True)
class MonthlyOpportunity:
    """An estimate comparing a monthly voucher with the usual split basket."""

    voucher: MonthlyVoucher
    discount_pct: float
    min_basket_aud: float
    estimated_savings_aud: float
    store_basket_aud: float
    all_at_store_total_aud: float | None
    beats_split_by_aud: float | None
    split_with_voucher_total_aud: float | None
    matched_items: int
    recommended: bool
    below_threshold: bool

    def sensor_attributes(self) -> dict[str, Any]:
        """Return the fields exposed in Home Assistant."""
        return {
            "discount_pct": self.discount_pct,
            "estimated_savings_aud": round(self.estimated_savings_aud, 2),
            "store_basket_aud": round(self.store_basket_aud, 2),
            "all_at_store_total_aud": self.all_at_store_total_aud,
            "beats_split_by_aud": self.beats_split_by_aud,
            "used_this_period": self.voucher.used_this_period,
            "resets_on": self.voucher.resets_on,
        }

    def to_dict(self) -> dict[str, Any]:
        """Return the estimates and voucher controls for the card."""
        return {
            **self.sensor_attributes(),
            "applied_for_trip": self.voucher.applied_for_trip,
            "min_basket_aud": self.min_basket_aud,
            "split_with_voucher_total_aud": self.split_with_voucher_total_aud,
            "matched_items": self.matched_items,
            "recommended": self.recommended,
            "below_threshold": self.below_threshold,
        }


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
    applied_discount_pct: float = 0.0
    promo_text: str = ""
    promo_ends_at: str | None = None
    shipping_note: str = ""
    prime_note: str = ""

    @property
    def effective_price_aud(self) -> float:
        """Return the pack price after the always-on percentage."""
        return self.price_aud * (1 - self.applied_discount_pct / 100)

    @property
    def effective_unit_price_aud(self) -> float | None:
        """Return the unit price after the always-on percentage, when present."""
        if self.unit_price_aud is None:
            return None
        return self.unit_price_aud * (1 - self.applied_discount_pct / 100)

    def as_cached(self) -> ProductCandidate:
        """Return a copy marked as coming from cache."""
        return replace(self, source="cache")

    def with_discount(self, pct: float) -> ProductCandidate:
        """Return shelf pricing with the configured always-on discount."""
        return replace(self, applied_discount_pct=pct)

    def to_dict(self) -> dict[str, Any]:
        """Serialize candidate to JSON-safe dictionary."""
        return {
            "retailer": str(self.retailer),
            "product_id": self.product_id,
            "name": self.name,
            "brand": self.brand,
            "pack_size_text": self.pack_size_text,
            "price_aud": round(float(self.price_aud), 2),
            "effective_price_aud": self.effective_price_aud,
            "effective_unit_price_aud": self.effective_unit_price_aud,
            "applied_discount_pct": self.applied_discount_pct,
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
            "promo_text": self.promo_text,
            "promo_ends_at": self.promo_ends_at,
            "shipping_note": self.shipping_note,
            "prime_note": self.prime_note,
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
            applied_discount_pct=float(data.get("applied_discount_pct", 0.0)),
            promo_text=str(data.get("promo_text") or ""),
            promo_ends_at=data.get("promo_ends_at"),
            shipping_note=str(data.get("shipping_note") or ""),
            prime_note=str(data.get("prime_note") or ""),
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
    search_query: str = ""
    quantity: int = 1
    bought: bool = False
    bought_at: str | None = None
    bought_store: RetailerId | None = None
    matches: dict[RetailerId, ProductCandidate] = field(default_factory=dict)
    candidates: dict[RetailerId, list[ProductCandidate]] = field(default_factory=dict)
    pinned: dict[RetailerId, str] = field(default_factory=dict)
    # Products chosen for this item only (picked from a suggestion); they outlast refreshes.
    preferred: dict[RetailerId, str] = field(default_factory=dict)
    selected_store: RetailerId | None = None
    manual_store_override: bool = False

    def __post_init__(self) -> None:
        if not self.search_query:
            self.search_query = self.name

    def to_dict(self, discounts: dict[RetailerId, StoreDiscount] | None = None) -> dict[str, Any]:
        """Serialize item to JSON-safe dictionary."""

        def candidate_payload(candidate: ProductCandidate) -> dict[str, Any]:
            if discounts is not None:
                discount = discounts.get(candidate.retailer)
                candidate = candidate.with_discount(
                    discount.always_on_discount_pct if discount else 0
                )
            return candidate.to_dict()

        return {
            "uid": self.uid,
            "name": self.name,
            "search_query": self.search_query or self.name,
            "normalized_query": self.normalized_query,
            "quantity": int(self.quantity),
            "bought": bool(self.bought),
            "bought_at": self.bought_at,
            "bought_store": str(self.bought_store) if self.bought_store else None,
            "matches": {str(k): candidate_payload(v) for k, v in self.matches.items()},
            "candidates": {
                str(k): [candidate_payload(c) for c in v] for k, v in self.candidates.items()
            },
            "pinned": {str(k): v for k, v in self.pinned.items()},
            "preferred": {str(k): v for k, v in self.preferred.items()},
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
            search_query=str(data.get("search_query") or data["name"]),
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
            preferred={RetailerId(k): str(v) for k, v in data.get("preferred", {}).items()},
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
    baseline_split_total_aud: float | None = None
    monthly_opportunities: dict[RetailerId, MonthlyOpportunity] = field(default_factory=dict)
    trip_discount_rates: dict[RetailerId, float] = field(default_factory=dict)
    single_store_discount_rates: dict[RetailerId, float] = field(default_factory=dict)

    @property
    def recommended_retailer(self) -> RetailerId | None:
        """Choose the recommended retailer with the largest voucher savings."""
        return max(
            (
                store
                for store, opportunity in self.monthly_opportunities.items()
                if opportunity.recommended
            ),
            key=lambda store: self.monthly_opportunities[store].estimated_savings_aud,
            default=None,
        )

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
            "baseline_split_total_aud": self.baseline_split_total_aud,
            "monthly_opportunities": {
                str(k): v.to_dict() for k, v in self.monthly_opportunities.items()
            },
            "recommended_retailer": self.recommended_retailer,
            "trip_discount_rates": self.trip_discount_rates,
            "single_store_discount_rates": self.single_store_discount_rates,
        }
