"""Woolworths AU direct public catalog adapter."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import aiohttp

from ..const import DEFAULT_REQUEST_TIMEOUT_SECONDS
from ..matcher import normalize_unit_price
from ..models import ProductCandidate, RetailerId
from .base import ProviderResult, RetailerThrottler, fetch_json_safely

WOOLWORTHS_SEARCH_URL = "https://www.woolworths.com.au/apis/ui/Search/products"


class WoolworthsProvider:
    """Polite direct adapter for Woolworths AU public search catalog.

    Note: Woolworths protects its public web search endpoint with Akamai edge
    rules that frequently return HTTP 403 to non-browser HTTP clients. This
    adapter never attempts anti-bot evasion and instead classifies 403 cleanly
    as 'blocked' so cache or BYO REST / Apify fallback can be used.
    """

    retailer = RetailerId.WOOLWORTHS
    pricing_scope = "postcode"
    supports_native_search = False  # Akamai blocks non-browser clients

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
        """Query Woolworths public product search endpoint."""
        params = {
            "searchTerm": query,
            "pageSize": str(max(1, min(limit * 2, 24))),
            "pageNumber": "1",
            "postcode": postcode,
        }
        payload, err_result = await fetch_json_safely(
            self._session,
            self.retailer,
            WOOLWORTHS_SEARCH_URL,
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
        """Parse Woolworths search JSON into normalized ProductCandidates."""
        if not isinstance(payload, dict):
            return []

        results: list[ProductCandidate] = []
        groups = payload.get("Products") or []
        for group in groups:
            if not isinstance(group, dict):
                continue
            nested = group.get("Products")
            items = nested if isinstance(nested, list) else [group]
            for item in items:
                if not isinstance(item, dict):
                    continue
                price_raw = item.get("Price")
                if price_raw is None:
                    continue
                try:
                    price_aud = float(price_raw)
                except (TypeError, ValueError):
                    continue
                if price_aud <= 0:
                    continue

                stockcode = str(item.get("Stockcode") or item.get("Barcode") or "")
                if not stockcode:
                    continue

                name = str(item.get("DisplayName") or item.get("Name") or "").strip()
                brand = str(item.get("Brand") or "").strip()
                pack_size = str(item.get("PackageSize") or "").strip()

                was_raw = item.get("WasPrice")
                was_price: float | None = None
                if was_raw is not None:
                    try:
                        parsed_was = float(was_raw)
                        if parsed_was > price_aud:
                            was_price = parsed_was
                    except (TypeError, ValueError):
                        was_price = None

                on_special = bool(item.get("IsOnSpecial", False)) or (was_price is not None)
                cup_string = str(item.get("CupString") or "")
                unit_price_aud, unit_measure, unit_display = normalize_unit_price(
                    cup_string,
                    price_aud,
                    pack_size or name,
                )

                slug = str(item.get("UrlFriendlyName") or "").strip()
                product_url = (
                    f"https://www.woolworths.com.au/shop/productdetails/{stockcode}/{slug}"
                    if slug
                    else f"https://www.woolworths.com.au/shop/productdetails/{stockcode}"
                )

                results.append(
                    ProductCandidate(
                        retailer=self.retailer,
                        product_id=stockcode,
                        name=name,
                        brand=brand,
                        pack_size_text=pack_size,
                        price_aud=round(price_aud, 2),
                        was_price_aud=round(was_price, 2) if was_price is not None else None,
                        on_special=on_special,
                        unit_price_aud=unit_price_aud,
                        unit_measure=unit_measure,
                        unit_price_display=unit_display,
                        in_stock=bool(item.get("IsInStock", True)),
                        image_url=item.get("SmallImageFile") or item.get("MediumImageFile"),
                        product_url=product_url,
                        source="direct",
                        fetched_at=fetched_at,
                    )
                )
                if len(results) >= max(limit * 2, 10):
                    return results

        return results
