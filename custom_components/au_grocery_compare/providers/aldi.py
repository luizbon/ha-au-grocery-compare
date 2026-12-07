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
_DOLLAR_RE = re.compile(r"\$\s*(\d+(?:\.\d+)?)")


def _parse_dollar_string(value: Any) -> float | None:
    if not value:
        return None
    match = _DOLLAR_RE.search(str(value))
    return float(match.group(1)) if match else None


class AldiProvider:
    """Polite direct adapter for ALDI AU v3 public product search catalog."""

    retailer = RetailerId.ALDI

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
        params = {
            "currency": "AUD",
            "serviceType": "walk-in",
            "q": query,
            "limit": str(max(1, min(limit * 2, 24))),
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

            name = str(item.get("name") or "").strip()
            brand = str(item.get("brandName") or "").strip()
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
                    in_stock=not bool(item.get("notForSale", False)),
                    image_url=image_url,
                    product_url=product_url,
                    source="direct",
                    fetched_at=fetched_at,
                )
            )
            if len(results) >= max(limit * 2, 10):
                break

        return results
