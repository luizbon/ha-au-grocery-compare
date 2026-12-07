"""BYO REST / Apify optional price provider."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import aiohttp

from ..const import DEFAULT_REQUEST_TIMEOUT_SECONDS
from ..matcher import normalize_unit_price
from ..models import ProductCandidate, RetailerId
from .base import ProviderResult, RetailerThrottler, fetch_json_safely


class ByoRestProvider:
    """Optional user-configured REST or Apify dataset provider."""

    pricing_scope = "postcode"

    def __init__(
        self,
        session: aiohttp.ClientSession,
        retailer: RetailerId,
        endpoint_url: str,
        token: str | None = None,
        throttler: RetailerThrottler | None = None,
        timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self._session = session
        self.retailer = retailer
        self._endpoint_url = endpoint_url.strip()
        self._token = token.strip() if token else None
        self._throttler = throttler or RetailerThrottler()
        self._timeout = timeout_seconds

    async def search(self, query: str, postcode: str, limit: int) -> ProviderResult:
        """Query the user-configured BYO REST/Apify endpoint for one retailer."""
        headers: dict[str, str] = {}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        params = {
            "query": query,
            "postcode": postcode,
            "retailer": str(self.retailer),
            "limit": str(max(1, limit)),
        }
        payload, err_result = await fetch_json_safely(
            self._session,
            self.retailer,
            self._endpoint_url,
            params=params,
            headers=headers,
            throttler=self._throttler,
            timeout_seconds=self._timeout,
            source="byo",
        )
        if err_result is not None:
            return err_result

        now_iso = datetime.now(UTC).isoformat()
        candidates = self._parse_payload(payload, now_iso, limit)
        return ProviderResult(
            retailer=self.retailer,
            status="ok",
            candidates=candidates,
            source="byo",
        )

    def _parse_payload(self, payload: Any, fetched_at: str, limit: int) -> list[ProductCandidate]:
        """Parse keyed-dict or flat-list BYO JSON into ProductCandidates."""
        raw_items: list[dict[str, Any]] = []
        retailer_key = str(self.retailer)

        if isinstance(payload, list):
            for entry in payload:
                if not isinstance(entry, dict):
                    continue
                entry_retailer = str(entry.get("retailer") or retailer_key).lower()
                if entry_retailer == retailer_key:
                    raw_items.append(entry)
        elif isinstance(payload, dict):
            container = (
                payload.get("results") if isinstance(payload.get("results"), dict) else payload
            )
            if isinstance(container.get(retailer_key), list):
                raw_items = [x for x in container[retailer_key] if isinstance(x, dict)]
            elif isinstance(payload.get("items"), list):
                for entry in payload["items"]:
                    if not isinstance(entry, dict):
                        continue
                    entry_retailer = str(entry.get("retailer") or retailer_key).lower()
                    if entry_retailer == retailer_key:
                        raw_items.append(entry)

        results: list[ProductCandidate] = []
        for idx, item in enumerate(raw_items):
            price_raw = item.get("price_aud", item.get("price"))
            if price_raw is None:
                continue
            try:
                price_aud = float(price_raw)
            except (TypeError, ValueError):
                continue
            if price_aud <= 0:
                continue

            product_id = str(item.get("product_id") or item.get("id") or f"byo-{idx}")
            name = str(item.get("name") or "").strip()
            brand = str(item.get("brand") or "").strip()
            pack_size = str(item.get("pack_size_text") or item.get("pack_size") or "").strip()

            was_price: float | None = None
            was_raw = item.get("was_price_aud", item.get("was_price"))
            if was_raw is not None:
                try:
                    parsed_was = float(was_raw)
                    if parsed_was > price_aud:
                        was_price = parsed_was
                except (TypeError, ValueError):
                    was_price = None

            unit_price_aud = item.get("unit_price_aud")
            unit_measure = item.get("unit_measure")
            unit_display = str(item.get("unit_price_display") or "")
            if unit_price_aud is None or not unit_measure:
                unit_price_aud, unit_measure, unit_display = normalize_unit_price(
                    unit_display,
                    price_aud,
                    pack_size or name,
                )
            else:
                unit_price_aud = float(unit_price_aud)
                if not unit_display:
                    unit_display = f"${unit_price_aud:.2f} / {unit_measure}"

            results.append(
                ProductCandidate(
                    retailer=self.retailer,
                    product_id=product_id,
                    name=name,
                    brand=brand,
                    pack_size_text=pack_size,
                    price_aud=round(price_aud, 2),
                    was_price_aud=round(was_price, 2) if was_price is not None else None,
                    on_special=bool(item.get("on_special", False)) or (was_price is not None),
                    unit_price_aud=unit_price_aud,
                    unit_measure=unit_measure,
                    unit_price_display=unit_display,
                    in_stock=bool(item.get("in_stock", True)),
                    image_url=item.get("image_url"),
                    product_url=item.get("product_url"),
                    source="byo",
                    fetched_at=str(item.get("fetched_at") or fetched_at),
                )
            )
            if len(results) >= max(limit * 2, 10):
                break

        return results
