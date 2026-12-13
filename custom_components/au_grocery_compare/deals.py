"""Watch list and deal detection for AU Grocery Compare (pure logic, no I/O)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .const import (
    DEAL_KIND_DISCOUNT,
    DEAL_KIND_HALF_PRICE,
    DEAL_KIND_MULTIBUY,
    HALF_PRICE_PCT,
    HALF_PRICE_TOLERANCE_PCT,
)
from .matcher import normalize_query, rank_candidates
from .models import ProductCandidate, RetailerId

_MULTIBUY_RE = re.compile(r"\b(\d{1,2})\s*(?:for|/)\s*\$?\s*(\d+(?:\.\d{1,2})?)", re.IGNORECASE)


@dataclass(slots=True)
class WatchEntry:
    """A product or search term watched at one store."""

    watch_id: str
    name: str
    retailer: RetailerId
    query: str
    product_id: str | None = None
    added_at: str = ""

    @property
    def key(self) -> str:
        """Identity used to avoid duplicate watches."""
        return f"{self.retailer}:{self.product_id or normalize_query(self.query)}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dictionary."""
        return {
            "watch_id": self.watch_id,
            "name": self.name,
            "retailer": str(self.retailer),
            "query": self.query,
            "product_id": self.product_id,
            "added_at": self.added_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WatchEntry:
        """Deserialize from a dictionary."""
        return cls(
            watch_id=str(data["watch_id"]),
            name=str(data["name"]),
            retailer=RetailerId(data["retailer"]),
            query=str(data.get("query") or data["name"]),
            product_id=str(data["product_id"]) if data.get("product_id") else None,
            added_at=str(data.get("added_at", "")),
        )


@dataclass(frozen=True, slots=True)
class Deal:
    """A qualifying promotion on a candidate."""

    kind: str
    price_aud: float
    was_price_aud: float
    percent_off: float
    saving_aud: float
    promo_text: str = ""
    ends_at: str | None = None
    multibuy_qty: int | None = None
    multibuy_total_aud: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dictionary."""
        return {
            "kind": self.kind,
            "price_aud": self.price_aud,
            "was_price_aud": self.was_price_aud,
            "percent_off": self.percent_off,
            "saving_aud": self.saving_aud,
            "promo_text": self.promo_text,
            "ends_at": self.ends_at,
            "multibuy_qty": self.multibuy_qty,
            "multibuy_total_aud": self.multibuy_total_aud,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Deal:
        """Deserialize from a dictionary."""
        return cls(
            kind=str(data["kind"]),
            price_aud=float(data["price_aud"]),
            was_price_aud=float(data["was_price_aud"]),
            percent_off=float(data["percent_off"]),
            saving_aud=float(data["saving_aud"]),
            promo_text=str(data.get("promo_text") or ""),
            ends_at=data.get("ends_at"),
            multibuy_qty=data.get("multibuy_qty"),
            multibuy_total_aud=data.get("multibuy_total_aud"),
        )


@dataclass(slots=True)
class WatchState:
    """Latest known outcome of checking one watch."""

    checked_at: str = ""
    candidate: ProductCandidate | None = None
    deal: Deal | None = None
    notified_key: str | None = None

    @property
    def deal_key(self) -> str | None:
        """Identity of the current deal, so each deal is announced once."""
        if self.deal is None or self.candidate is None:
            return None
        return (
            f"{self.candidate.product_id}:{self.deal.price_aud}:"
            f"{self.deal.was_price_aud}:{self.deal.ends_at or ''}"
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dictionary."""
        return {
            "checked_at": self.checked_at,
            "candidate": self.candidate.to_dict() if self.candidate else None,
            "deal": self.deal.to_dict() if self.deal else None,
            "notified_key": self.notified_key,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WatchState:
        """Deserialize from a dictionary."""
        return cls(
            checked_at=str(data.get("checked_at", "")),
            candidate=ProductCandidate.from_dict(data["candidate"])
            if data.get("candidate")
            else None,
            deal=Deal.from_dict(data["deal"]) if data.get("deal") else None,
            notified_key=data.get("notified_key"),
        )


def _percent(regular: float, now: float) -> float:
    return round((regular - now) / regular * 100, 1)


def _offer(
    candidate: ProductCandidate,
) -> tuple[str, float, float, int | None, float | None] | None:
    """Read a promotion as (kind, price each, regular price, multi-buy qty, multi-buy total)."""
    multibuy = _MULTIBUY_RE.search(candidate.promo_text)
    if multibuy and int(multibuy.group(1)) > 1:
        qty, total = int(multibuy.group(1)), float(multibuy.group(2))
        regular = candidate.was_price_aud or candidate.price_aud
        return DEAL_KIND_MULTIBUY, round(total / qty, 2), regular, qty, total
    if candidate.was_price_aud is not None and candidate.was_price_aud > candidate.price_aud:
        return DEAL_KIND_DISCOUNT, candidate.price_aud, candidate.was_price_aud, None, None
    return None


def detect_deal(candidate: ProductCandidate, min_percent: float) -> Deal | None:
    """Return the deal on a candidate when it meets the minimum discount, else None."""
    offer = _offer(candidate) if candidate.in_stock and candidate.price_aud > 0 else None
    if offer is None:
        return None
    kind, price, was, qty, total = offer
    if price >= was:
        return None
    percent = _percent(was, price)
    if percent < min_percent:
        return None
    if kind == DEAL_KIND_DISCOUNT and percent >= HALF_PRICE_PCT - HALF_PRICE_TOLERANCE_PCT:
        kind = DEAL_KIND_HALF_PRICE
    return Deal(
        kind=kind,
        price_aud=price,
        was_price_aud=round(was, 2),
        percent_off=percent,
        saving_aud=round(was - price, 2),
        promo_text=candidate.promo_text,
        ends_at=candidate.promo_ends_at,
        multibuy_qty=qty,
        multibuy_total_aud=total,
    )


def evaluate_watch(
    watch: WatchEntry,
    pool: list[ProductCandidate],
    *,
    min_percent: float,
    max_candidates: int,
) -> tuple[ProductCandidate | None, Deal | None]:
    """Pick the product to report for a watch and its deal, if any."""
    stock = [c for c in pool if c.retailer == watch.retailer]
    if watch.product_id:
        matches = [c for c in stock if c.product_id == watch.product_id]
    else:
        _, matches = rank_candidates(watch.query, stock, max_candidates=max_candidates)
    deals = [(deal, c) for c in matches if (deal := detect_deal(c, min_percent)) is not None]
    if deals:
        deal, candidate = max(deals, key=lambda pair: pair[0].percent_off)
        return candidate, deal
    return (matches[0] if matches else None), None
