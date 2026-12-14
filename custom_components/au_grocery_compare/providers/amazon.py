"""Amazon AU provider: grocery search results from a configurable multi-market Apify actor.

The actor returns plain search results (title, price, image, ASIN), so unlike the supermarkets
there is no unit price, brand, category, Prime flag or delivery fee. We therefore:

* derive pack size (and so unit price) from the title when it states one,
* filter obvious non-grocery noise and unrelated results using editable settings,
* flag every price with a delivery/Prime note, since delivery fees are not in the price.
"""

from __future__ import annotations

import math
import re
from typing import Any

import aiohttp

from ..const import (
    AMAZON_PRIME_NOTE,
    AMAZON_SHIPPING_NOTE,
    DEFAULT_AMAZON_ASSUME_PRIME,
    DEFAULT_AMAZON_DOMAIN,
    DEFAULT_AMAZON_EXCLUDE_TERMS,
    DEFAULT_AMAZON_FLAG_SHIPPING,
    DEFAULT_AMAZON_MAX_ITEMS,
    DEFAULT_AMAZON_SKIP_SPONSORED,
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
)
from ..matcher import normalize_query, normalize_unit_price
from ..models import ProductCandidate, RetailerId
from .apify import MAX_BATCH_ITEMS, ApifyProvider, _parse_float
from .base import RetailerThrottler

_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|litres?|liters?|l)\b", re.IGNORECASE)
_COUNT_RE = re.compile(
    r"(\d+)\s*(?:count|ct|pcs|pieces|nappies|wipes|sheets|tablets|capsules|pods|bags|rolls)\b",
    re.IGNORECASE,
)
_MULTI_RES = (
    re.compile(r"pack\s+of\s+(\d+)", re.IGNORECASE),
    re.compile(r"\b(\d+)\s*[- ]?(?:pack|pk)\b", re.IGNORECASE),
    re.compile(r"[*x\u00d7]\s*(\d+)\b", re.IGNORECASE),
)
_UNIT_NAMES = {"litre": "L", "litres": "L", "liter": "L", "liters": "L"}
_STOP = frozenset({"the", "a", "an", "and", "with", "of", "for", "in", "by", "x"})


def parse_exclude_terms(raw: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Split a comma/newline separated setting into lowercase terms."""
    if raw is None:
        return ()
    parts = re.split(r"[,\n]", raw) if isinstance(raw, str) else list(raw)
    return tuple(term.strip().lower() for term in parts if term and term.strip())


def pack_size_from_title(title: str) -> str:
    """Build canonical pack text ('3 x 1L', '5kg', '192pk') from an Amazon listing title."""
    size = _SIZE_RE.search(title)
    if size:
        unit = _UNIT_NAMES.get(size.group(2).lower(), size.group(2))
        base = f"{size.group(1)}{unit}"
        for pattern in _MULTI_RES:
            match = pattern.search(title)
            if match and int(match.group(1)) > 1:
                return f"{int(match.group(1))} x {base}"
        return base
    count = _COUNT_RE.search(title)
    if count:
        return f"{count.group(1)}pk"
    return ""


def _tokens(text: str) -> set[str]:
    tokens = set()
    for tok in normalize_query(text).split():
        if tok in _STOP or any(ch.isdigit() for ch in tok):
            continue
        tokens.add(tok[:-1] if len(tok) > 3 and tok.endswith("s") else tok)
    return tokens


def is_relevant(title: str, keyword: str) -> bool:
    """At least half of the search words must appear in the title (size words are ignored)."""
    wanted = _tokens(keyword)
    if not wanted:
        return True
    have = _tokens(title)
    return len(wanted & have) >= math.ceil(len(wanted) / 2)


class AmazonProvider(ApifyProvider):
    """Amazon AU search via a configurable Apify actor, batched into one run per lookup."""

    pricing_scope = "national"
    supports_native_search = False  # always billed through Apify, never used for typeahead

    def __init__(
        self,
        session: aiohttp.ClientSession,
        actor_id: str,
        token: str,
        *,
        domain: str = DEFAULT_AMAZON_DOMAIN,
        max_items_per_term: int = DEFAULT_AMAZON_MAX_ITEMS,
        exclude_terms: str | list[str] | tuple[str, ...] | None = DEFAULT_AMAZON_EXCLUDE_TERMS,
        skip_sponsored: bool = DEFAULT_AMAZON_SKIP_SPONSORED,
        flag_shipping: bool = DEFAULT_AMAZON_FLAG_SHIPPING,
        assume_prime: bool = DEFAULT_AMAZON_ASSUME_PRIME,
        throttler: RetailerThrottler | None = None,
        timeout_seconds: float = float(DEFAULT_EXTERNAL_TIMEOUT_SECONDS),
    ) -> None:
        super().__init__(
            session,
            RetailerId.AMAZON,
            actor_id,
            token,
            throttler=throttler,
            timeout_seconds=timeout_seconds,
        )
        self._domain = domain.strip() or DEFAULT_AMAZON_DOMAIN
        self._per_term = max(1, int(max_items_per_term))
        self._exclude = parse_exclude_terms(exclude_terms)
        self._skip_sponsored = skip_sponsored
        self._flag_shipping = flag_shipping
        self._assume_prime = assume_prime

    def _max_items(self, terms: list[str], limit: int) -> int:
        return min(self._per_term * len(terms), MAX_BATCH_ITEMS)

    def _build_input(self, terms: list[str], postcode: str, max_items: int) -> dict[str, Any]:
        return {"keywords": list(terms), "domain": self._domain, "maxItems": max_items}

    def _parse_dataset(self, payload: Any, fetched_at: str, limit: int) -> list[ProductCandidate]:
        """Normalize actor rows into grocery candidates, dropping noise."""
        if not isinstance(payload, list):
            return []
        results: list[ProductCandidate] = []
        seen: set[str] = set()
        for item in payload:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            asin = str(item.get("asin") or "").strip()
            price = _parse_float(item.get("price"))
            if not title or not asin or asin in seen or price is None or price <= 0:
                continue
            if self._skip_sponsored and item.get("sponsored"):
                continue
            lowered = title.lower()
            if any(term in lowered for term in self._exclude):
                continue
            if not is_relevant(title, str(item.get("keyword") or "")):
                continue
            seen.add(asin)

            pack = pack_size_from_title(title)
            unit_price, unit_measure, unit_display = normalize_unit_price(None, price, pack)
            image = item.get("image")
            url = item.get("url")
            # The actor's "listPrice" is not a was-price (it is often a per-unit figure), so it
            # is deliberately ignored rather than shown as a fake special.
            results.append(
                ProductCandidate(
                    retailer=RetailerId.AMAZON,
                    product_id=asin,
                    name=title,
                    brand="",
                    pack_size_text=pack,
                    price_aud=round(price, 2),
                    unit_price_aud=unit_price,
                    unit_measure=unit_measure,
                    unit_price_display=unit_display,
                    image_url=str(image) if image else None,
                    product_url=str(url) if url else None,
                    source="apify",
                    shipping_note=(
                        AMAZON_SHIPPING_NOTE
                        if self._flag_shipping and not self._assume_prime
                        else ""
                    ),
                    prime_note=AMAZON_PRIME_NOTE if self._assume_prime else "",
                    fetched_at=str(item.get("scrapedAt") or fetched_at),
                )
            )
        return results
