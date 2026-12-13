"""Bounded per-product, per-store price history (pure logic, persisted by the storage layer)."""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from .const import DAYS_PER_MONTH, HISTORY_MAX_PRODUCTS, HISTORY_SPARKLINE_POINTS
from .models import ProductCandidate, RetailerId

# One stored point: [iso date, shelf price, was price or None, deal flag 0/1]
Point = list[Any]


def _key(retailer: RetailerId | str, product_id: str) -> str:
    return f"{retailer}:{product_id}"


class PriceHistory:
    """Daily shelf prices per product and store, pruned by age and product count."""

    def __init__(self, data: dict[str, dict[str, Any]] | None = None) -> None:
        self._products: dict[str, dict[str, Any]] = data or {}

    def to_dict(self) -> dict[str, dict[str, Any]]:
        """Return the JSON-safe persisted form."""
        return self._products

    @classmethod
    def from_dict(cls, raw: Any) -> PriceHistory:
        """Load persisted history, ignoring malformed entries."""
        products: dict[str, dict[str, Any]] = {}
        if isinstance(raw, dict):
            for key, entry in raw.items():
                if isinstance(entry, dict) and isinstance(entry.get("points"), list):
                    products[key] = entry
        return cls(products)

    def __len__(self) -> int:
        return len(self._products)

    def record(self, candidate: ProductCandidate, today: date) -> None:
        """Store today's price for a candidate; a later reading the same day replaces it."""
        entry = self._products.setdefault(
            _key(candidate.retailer, candidate.product_id), {"name": "", "points": []}
        )
        entry["name"] = candidate.name
        entry["touched"] = today.isoformat()
        deal = int(candidate.on_special or candidate.was_price_aud is not None)
        point: Point = [
            today.isoformat(),
            round(candidate.price_aud, 2),
            candidate.was_price_aud,
            deal,
        ]
        points: list[Point] = entry["points"]
        if points and points[-1][0] == point[0]:
            points[-1] = point
        else:
            points.append(point)

    def prune(self, today: date, retention_months: int) -> None:
        """Drop points past the retention window and the least recently touched products."""
        cutoff = (today - timedelta(days=round(retention_months * DAYS_PER_MONTH))).isoformat()
        for key in list(self._products):
            entry = self._products[key]
            entry["points"] = [p for p in entry["points"] if p[0] >= cutoff]
            if not entry["points"]:
                del self._products[key]
        excess = len(self._products) - HISTORY_MAX_PRODUCTS
        if excess > 0:
            stale = sorted(self._products, key=lambda k: self._products[k].get("touched", ""))
            for key in stale[:excess]:
                del self._products[key]

    def summary(self, retailer: RetailerId | str, product_id: str) -> dict[str, Any] | None:
        """Compact view for the card: lowest, typical, current, last deal date and a sparkline."""
        entry = self._products.get(_key(retailer, product_id))
        if not entry or len(entry["points"]) < 2:
            return None
        points: list[Point] = entry["points"]
        prices = [p[1] for p in points]
        deal_dates = [p[0] for p in points if p[3]]
        return {
            "lowest": min(prices),
            "typical": round(median(prices), 2),
            "current": prices[-1],
            "last_deal": deal_dates[-1] if deal_dates else None,
            "since": points[0][0],
            "series": _downsample(prices, HISTORY_SPARKLINE_POINTS),
        }


def _downsample(values: list[float], limit: int) -> list[float]:
    if len(values) <= limit:
        return values
    step = (len(values) - 1) / (limit - 1)
    return [values[round(i * step)] for i in range(limit)]
