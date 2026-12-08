"""ALDI AU direct public catalog adapter."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import aiohttp

from ..const import DEFAULT_REQUEST_TIMEOUT_SECONDS
from ..matcher import normalize_unit_price
from ..models import ProductCandidate, RetailerId
from .base import ProviderResult, RetailerThrottler, fetch_json_safely

ALDI_SEARCH_URL = "https://api.aldi.com.au/v3/product-search"
ALDI_ALLOWED_LIMITS: tuple[int, ...] = (12, 16, 24, 30, 32, 48, 60)
_DOLLAR_RE = re.compile(r"\$\s*(\d+(?:\.\d+)?)")


def _parse_dollar_string(value: Any) -> float | None:
    if not value:
        return None
    match = _DOLLAR_RE.search(str(value))
    return float(match.group(1)) if match else None


def _snap_aldi_limit(requested: int) -> int:
    """Snap page limit to ALDI AU v3 API's strict allowed page-size set."""
    target = max(12, requested * 2)
    for allowed in ALDI_ALLOWED_LIMITS:
        if allowed >= target:
            return allowed
    return ALDI_ALLOWED_LIMITS[-1]


def _format_brand(raw_brand: str) -> str:
    cleaned = raw_brand.strip()
    if cleaned.isupper():
        return cleaned.title()
    return cleaned


class AldiProvider:
    """Polite direct adapter for ALDI AU v3 public product search catalog.

    Note: ALDI AU's public walk-in catalog search returns national AUD pricing
    (servicePoint filtering returns empty payloads for walk-in search).
    """

    retailer = RetailerId.ALDI
    pricing_scope = "national"
    supports_native_search = True

    def __init__(
        self,
        session: aiohttp.ClientSession,
        throttler: RetailerThrottler | None = None,
        timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._session = session
        self._throttler = throttler or RetailerThrottler()
        self._timeout = timeout_seconds

    async def search(self, query: str, postcode: str, limit: int) -> ProviderResult:
        """Query ALDI AU public search endpoint."""
        del postcode  # ALDI AU v3 walk-in catalog search is national
        params = {
            "currency": "AUD",
            "serviceType": "walk-in",
            "q": query,
            "limit": str(_snap_aldi_limit(limit)),
            "offset": "0",
            "sort": "relevance",
        }
        payload, err_result = await fetch_json_safely(
            self._session,
            self.retailer,
            ALDI_SEARCH_URL,
            params=params,
            throttler=self._throttler,
            timeout_seconds=self._timeout,
            source="direct",
            pricing_scope=self.pricing_scope,
        )
        if err_result is not None:
            return err_result

        now_iso = datetime.now(UTC).isoformat()
        candidates = self._parse_payload(payload, now_iso, limit)
        return ProviderResult(
            retailer=self.retailer,
            status="ok",
            candidates=candidates,
            source="direct",
            pricing_scope=self.pricing_scope,
        )

    def _parse_payload(self, payload: Any, fetched_at: str, limit: int) -> list[ProductCandidate]:
        """Parse ALDI AU v3 JSON into normalized ProductCandidates."""
        if not isinstance(payload, dict):
            return []

        items = payload.get("data") or []
        results: list[ProductCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue

            sku = str(item.get("sku") or item.get("id") or "").strip()
            if not sku:
                continue

            price_obj = item.get("price") or {}
            if not isinstance(price_obj, dict):
                continue

            price_aud: float | None = None
            amount = price_obj.get("amount")
            if isinstance(amount, int):
                price_aud = amount / 100.0
            elif isinstance(amount, float):
                price_aud = amount / 100.0 if amount >= 50 else amount
            else:
                price_aud = _parse_dollar_string(price_obj.get("amountRelevantDisplay"))

            if price_aud is None or price_aud <= 0:
                continue

            was_price = _parse_dollar_string(price_obj.get("wasPriceDisplay"))
            if was_price is not None and was_price <= price_aud:
                was_price = None

            raw_name = str(item.get("name") or "").strip()
            brand = _format_brand(str(item.get("brandName") or ""))
            name = (
                f"{brand} {raw_name}".strip()
                if brand and brand.lower() not in raw_name.lower()
                else raw_name
            )
            pack_size = str(item.get("sellingSize") or "").strip()
            comparison_display = str(price_obj.get("comparisonDisplay") or "")

            unit_price_aud, unit_measure, unit_display = normalize_unit_price(
                comparison_display,
                price_aud,
                pack_size or name,
            )

            slug = str(item.get("urlSlugText") or "").strip()
            image_url: str | None = None
            assets = item.get("assets") or []
            if isinstance(assets, list) and assets and isinstance(assets[0], dict):
                raw_url = str(assets[0].get("url") or "")
                if raw_url:
                    image_url = raw_url.replace("{width}", "300").replace("{slug}", slug or sku)

            product_url = (
                f"https://www.aldi.com.au/product/{slug}-{sku}"
                if slug
                else "https://www.aldi.com.au/products/"
            )

            # ALDI AU sets notForSale=true on all walk-in items (no online checkout);
            # discontinued indicates unavailability in store.
            in_stock = not bool(item.get("discontinued", False))

            results.append(
                ProductCandidate(
                    retailer=self.retailer,
                    product_id=sku,
                    name=name,
                    brand=brand,
                    pack_size_text=pack_size,
                    price_aud=round(price_aud, 2),
                    was_price_aud=round(was_price, 2) if was_price is not None else None,
                    on_special=was_price is not None,
                    unit_price_aud=unit_price_aud,
                    unit_measure=unit_measure,
                    unit_price_display=unit_display,
                    in_stock=in_stock,
                    image_url=image_url,
                    product_url=product_url,
                    source="direct",
                    fetched_at=fetched_at,
                )
            )
            if len(results) >= max(limit * 2, 12):
                break

        return results
