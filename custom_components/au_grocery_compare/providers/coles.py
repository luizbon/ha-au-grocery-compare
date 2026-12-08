"""Coles AU direct public catalog adapter."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

import aiohttp

from ..const import DEFAULT_REQUEST_TIMEOUT_SECONDS
from ..matcher import normalize_unit_price
from ..models import ProductCandidate, RetailerId
from .base import (
    BYO_HINT,
    ProviderResult,
    RetailerThrottler,
    fetch_text_safely,
    looks_like_bot_challenge,
)

COLES_SEARCH_URL = "https://www.coles.com.au/search/products"
COLES_IMAGE_BASE = "https://productimages.coles.com.au/productimages"
_NEXT_DATA_RE = re.compile(
    r'<script\s+id="__NEXT_DATA__"\s+type="application/json">(.*?)</script>',
    re.DOTALL,
)


class ColesProvider:
    """Polite direct adapter for Coles AU public search catalog.

    Reads the public Next.js SSR search payload without any anti-bot evasion.
    If Coles returns HTTP 403/429 or an Imperva/Incapsula challenge page, this
    cleanly reports 'blocked'/'rate_limited' so cache or BYO fallback is used.
    """

    retailer = RetailerId.COLES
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
        """Query Coles public search page and parse embedded product results."""
        del postcode  # Coles public SSR search uses standard national/default store catalog
        params = {"q": query}
        text_and_ct, err_result = await fetch_text_safely(
            self._session,
            self.retailer,
            COLES_SEARCH_URL,
            params=params,
            headers={"Accept": "text/html,application/json;q=0.9,*/*;q=0.8"},
            throttler=self._throttler,
            timeout_seconds=self._timeout,
            source="direct",
            pricing_scope=self.pricing_scope,
        )
        if err_result is not None or text_and_ct is None:
            return err_result or ProviderResult(
                retailer=self.retailer,
                status="error",
                error="Empty response from Coles",
                source="direct",
                pricing_scope=self.pricing_scope,
            )

        body_text, content_type = text_and_ct
        payload = self._extract_payload(body_text, content_type)
        if payload is None:
            if looks_like_bot_challenge(body_text, content_type):
                return ProviderResult(
                    retailer=self.retailer,
                    status="blocked",
                    error=f"Bot challenge or HTML interstitial returned ({BYO_HINT})",
                    source="direct",
                    pricing_scope=self.pricing_scope,
                )
            return ProviderResult(
                retailer=self.retailer,
                status="error",
                error="Unable to parse Coles search results payload",
                source="direct",
                pricing_scope=self.pricing_scope,
            )

        now_iso = datetime.now(UTC).isoformat()
        candidates = self._parse_payload(payload, now_iso, limit)
        return ProviderResult(
            retailer=self.retailer,
            status="ok",
            candidates=candidates,
            source="direct",
            pricing_scope=self.pricing_scope,
        )

    @staticmethod
    def _extract_payload(body_text: str, content_type: str) -> dict[str, Any] | None:
        """Extract search results dict from Next.js __NEXT_DATA__ or direct JSON."""
        match = _NEXT_DATA_RE.search(body_text)
        if match:
            try:
                next_data = json.loads(match.group(1))
            except json.JSONDecodeError:
                return None
            if isinstance(next_data, dict):
                search_results = (
                    next_data.get("props", {}).get("pageProps", {}).get("searchResults")
                )
                if isinstance(search_results, dict):
                    return search_results
            return None

        if "json" in content_type.lower() or body_text.lstrip().startswith("{"):
            try:
                parsed = json.loads(body_text)
            except json.JSONDecodeError:
                return None
            return parsed if isinstance(parsed, dict) else None

        return None

    def _parse_payload(self, payload: Any, fetched_at: str, limit: int) -> list[ProductCandidate]:
        """Parse Coles search JSON into normalized ProductCandidates."""
        if not isinstance(payload, dict):
            return []

        items = payload.get("results") or []
        results: list[ProductCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            item_type = item.get("_type")
            if item_type and item_type != "PRODUCT":
                continue

            pricing = item.get("pricing")
            if not isinstance(pricing, dict):
                continue

            now_raw = pricing.get("now")
            if now_raw is None:
                continue
            try:
                price_aud = float(now_raw)
            except (TypeError, ValueError):
                continue
            if price_aud <= 0:
                continue

            product_id = str(item.get("id") or "")
            if not product_id:
                continue

            brand = str(item.get("brand") or "").strip()
            raw_name = str(item.get("name") or "").strip()
            pack_size = str(item.get("size") or "").strip()
            display_name = raw_name
            if brand and brand.lower() not in raw_name.lower():
                display_name = f"{brand} {raw_name}".strip()
            if pack_size and pack_size.lower() not in display_name.lower():
                display_name = f"{display_name} {pack_size}".strip()

            was_price: float | None = None
            was_raw = pricing.get("was")
            if was_raw is not None:
                try:
                    parsed_was = float(was_raw)
                    if parsed_was > price_aud:
                        was_price = parsed_was
                except (TypeError, ValueError):
                    was_price = None

            promo = str(pricing.get("promotionType") or "").upper()
            on_special = (promo in {"SPECIAL", "HALF_PRICE", "HALFPRICE"}) or (
                was_price is not None
            )

            comparable = str(pricing.get("comparable") or "")
            unit_price_aud, unit_measure, unit_display = normalize_unit_price(
                comparable,
                price_aud,
                pack_size or display_name,
            )

            image_url: str | None = None
            image_uris = item.get("imageUris") or []
            if isinstance(image_uris, list) and image_uris:
                first_uri = image_uris[0]
                if isinstance(first_uri, dict) and first_uri.get("uri"):
                    uri = str(first_uri["uri"])
                    image_url = uri if uri.startswith("http") else f"{COLES_IMAGE_BASE}{uri}"

            results.append(
                ProductCandidate(
                    retailer=self.retailer,
                    product_id=product_id,
                    name=display_name,
                    brand=brand,
                    pack_size_text=pack_size,
                    price_aud=round(price_aud, 2),
                    was_price_aud=round(was_price, 2) if was_price is not None else None,
                    on_special=on_special,
                    unit_price_aud=unit_price_aud,
                    unit_measure=unit_measure,
                    unit_price_display=unit_display,
                    in_stock=bool(item.get("availability", True)),
                    image_url=image_url,
                    product_url=f"https://www.coles.com.au/product/{product_id}",
                    source="direct",
                    fetched_at=fetched_at,
                )
            )
            if len(results) >= max(limit * 2, 10):
                break

        return results
