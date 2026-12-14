"""Native Apify v2 run-sync price provider for AU Grocery Compare."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

import aiohttp

from ..const import DEFAULT_EXTERNAL_TIMEOUT_SECONDS
from ..matcher import normalize_unit_price
from ..models import ProductCandidate, RetailerId
from .base import DEFAULT_HEADERS, ProviderResult, RetailerThrottler, redact_secret

APIFY_RUN_SYNC_URL = "https://api.apify.com/v2/acts/{actor_slug}/run-sync-get-dataset-items"

# Accepts "owner~actor-name", "owner/actor-name" (normalized to "~"), or raw Apify alphanumeric actor ID
_ACTOR_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}[~/][A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ACTOR_RAW_ID_RE = re.compile(r"^[A-Za-z0-9]{10,32}$")
MAX_BATCH_ITEMS = 200
_PROMO_TEXT_KEYS = (
    "promo_text",
    "promotionText",
    "specialText",
    "offerDescription",
    "multiBuy",
    "promotion",
    "badge",
)
_PROMO_END_KEYS = (
    "promo_ends_at",
    "specialEndDate",
    "promotionEndDate",
    "offerEndDate",
    "saleEndDate",
    "endDate",
)
_DOLLAR_RE = re.compile(r"\$\s*(\d+(?:\.\d+)?)")

_RETAILER_ALIASES: dict[str, RetailerId] = {
    "woolworths": RetailerId.WOOLWORTHS,
    "woolies": RetailerId.WOOLWORTHS,
    "wow": RetailerId.WOOLWORTHS,
    "coles": RetailerId.COLES,
    "aldi": RetailerId.ALDI,
    "aldi au": RetailerId.ALDI,
    "aldi australia": RetailerId.ALDI,
}


def normalize_apify_actor_id(raw: str | None) -> str | None:
    """Validate and normalize an Apify actor identifier to v2 tilde format (owner~actor)."""
    if not raw:
        return None
    cleaned = raw.strip()
    if ".." in cleaned or "://" in cleaned:
        return None
    if _ACTOR_SLUG_RE.fullmatch(cleaned):
        return cleaned.replace("/", "~", 1)
    if _ACTOR_RAW_ID_RE.fullmatch(cleaned):
        return cleaned
    return None


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _DOLLAR_RE.search(str(value))
    if match:
        return float(match.group(1))
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _first_text(item: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _parse_retailer(value: Any) -> RetailerId | None:
    if not value:
        return None
    key = str(value).strip().lower()
    return _RETAILER_ALIASES.get(key)


class ApifyProvider:
    """Native Apify v2 Run-Sync provider using Authorization: Bearer auth."""

    pricing_scope = "postcode"

    def __init__(
        self,
        session: aiohttp.ClientSession,
        retailer: RetailerId,
        actor_id: str,
        token: str,
        throttler: RetailerThrottler | None = None,
        timeout_seconds: float = float(DEFAULT_EXTERNAL_TIMEOUT_SECONDS),
    ) -> None:
        self._session = session
        self.retailer = retailer
        self._actor_slug = normalize_apify_actor_id(actor_id)
        self._token = token.strip()
        self._throttler = throttler or RetailerThrottler()
        self._timeout = max(5.0, float(timeout_seconds))

    async def search(self, query: str, postcode: str, limit: int) -> ProviderResult:
        """Run the configured Apify actor synchronously and normalize dataset items."""
        return await self.search_terms([query], postcode, limit)

    async def search_terms(self, terms: list[str], postcode: str, limit: int) -> ProviderResult:
        """Run ONE actor run for several search terms (a single billed run)."""
        if not self._actor_slug:
            return ProviderResult(
                retailer=self.retailer,
                status="error",
                error="Invalid Apify actor ID configured in Options Flow",
                source="apify",
                pricing_scope=self.pricing_scope,
            )
        if not self._token:
            return ProviderResult(
                retailer=self.retailer,
                status="auth_error",
                error="Apify API token is missing — configure it in Options Flow",
                source="apify",
                pricing_scope=self.pricing_scope,
            )

        if self._throttler is not None:
            await self._throttler.wait()

        url = APIFY_RUN_SYNC_URL.format(actor_slug=self._actor_slug)
        max_items = self._max_items(terms, limit)
        params = {
            "format": "json",
            "timeout": str(int(self._timeout)),
            "limit": str(max(10, max_items)),
        }
        headers = {
            **DEFAULT_HEADERS,
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        actor_input = self._build_input(terms, postcode, max_items)
        timeout = aiohttp.ClientTimeout(total=self._timeout)

        try:
            async with self._session.post(
                url,
                params=params,
                headers=headers,
                json=actor_input,
                timeout=timeout,
            ) as resp:
                if resp.status in (401, 403):
                    return ProviderResult(
                        retailer=self.retailer,
                        status="auth_error",
                        error=f"Apify authentication failed (HTTP {resp.status} — check API token in Options Flow)",
                        source="apify",
                        pricing_scope=self.pricing_scope,
                    )
                if resp.status == 402:
                    return ProviderResult(
                        retailer=self.retailer,
                        status="quota_exceeded",
                        error="Apify credit limit reached (HTTP 402 — check Apify plan usage)",
                        source="apify",
                        pricing_scope=self.pricing_scope,
                    )
                if resp.status == 429:
                    return ProviderResult(
                        retailer=self.retailer,
                        status="rate_limited",
                        error="Apify rate limited (HTTP 429 Too Many Requests)",
                        source="apify",
                        pricing_scope=self.pricing_scope,
                    )
                if resp.status >= 400:
                    return ProviderResult(
                        retailer=self.retailer,
                        status="error",
                        error=f"Apify returned HTTP {resp.status}",
                        source="apify",
                        pricing_scope=self.pricing_scope,
                    )

                body_text = await resp.text()
                try:
                    payload = json.loads(body_text)
                except json.JSONDecodeError as err:
                    return ProviderResult(
                        retailer=self.retailer,
                        status="error",
                        error=redact_secret(f"Invalid Apify JSON response: {err.msg}", self._token),
                        source="apify",
                        pricing_scope=self.pricing_scope,
                    )

        except TimeoutError:
            return ProviderResult(
                retailer=self.retailer,
                status="error",
                error=f"Apify request timed out after {self._timeout:.0f}s",
                source="apify",
                pricing_scope=self.pricing_scope,
            )
        except aiohttp.ClientError as err:
            return ProviderResult(
                retailer=self.retailer,
                status="error",
                error=redact_secret(f"Apify network error: {type(err).__name__}", self._token),
                source="apify",
                pricing_scope=self.pricing_scope,
            )

        now_iso = datetime.now(UTC).isoformat()
        candidates = self._parse_dataset(payload, now_iso, max(limit, max_items // 2))
        return ProviderResult(
            retailer=self.retailer,
            status="ok",
            candidates=candidates,
            source="apify",
            pricing_scope=self.pricing_scope,
        )

    def _max_items(self, terms: list[str], limit: int) -> int:
        """Dataset cap for one batched run (a single billed run)."""
        per_term = max(5, min(limit * 2, 24))
        return min(per_term * len(terms), MAX_BATCH_ITEMS)

    def _build_input(self, terms: list[str], postcode: str, max_items: int) -> dict[str, Any]:
        """Actor input for the default AU supermarket actor."""
        return {
            "searchTerms": list(terms),
            "query": terms[0],
            "search": terms[0],
            "stores": [str(self.retailer)],
            "supermarkets": [str(self.retailer)],
            "retailer": str(self.retailer),
            "postcode": postcode,
            "maxItemsPerStore": max_items,
            "maxResults": max_items,
        }

    def _parse_dataset(self, payload: Any, fetched_at: str, limit: int) -> list[ProductCandidate]:
        """Parse Apify dataset items into canonical ProductCandidates for this retailer."""
        raw_items: list[dict[str, Any]] = []
        if isinstance(payload, list):
            raw_items = [entry for entry in payload if isinstance(entry, dict)]
        elif isinstance(payload, dict):
            for key in ("items", "data", "results"):
                val = payload.get(key)
                if isinstance(val, list):
                    raw_items = [entry for entry in val if isinstance(entry, dict)]
                    break
                if isinstance(val, dict) and isinstance(val.get(str(self.retailer)), list):
                    raw_items = [
                        entry for entry in val[str(self.retailer)] if isinstance(entry, dict)
                    ]
                    break

        results: list[ProductCandidate] = []
        for idx, item in enumerate(raw_items):
            raw_store = (
                item.get("retailer")
                or item.get("store")
                or item.get("supermarket")
                or item.get("chain")
                or item.get("sourceStore")
            )
            parsed_store = _parse_retailer(raw_store)
            if raw_store is not None and parsed_store is not None and parsed_store != self.retailer:
                continue

            price_aud = _parse_float(
                item.get("price_aud")
                if item.get("price_aud") is not None
                else item.get("price", item.get("Price", item.get("currentPrice")))
            )
            if price_aud is None or price_aud <= 0:
                continue

            product_id = str(
                item.get("product_id")
                or item.get("productId")
                or item.get("stockcode")
                or item.get("Stockcode")
                or item.get("sku")
                or item.get("id")
                or item.get("barcode")
                or f"apify-{self.retailer}-{idx}"
            ).strip()

            name = str(
                item.get("name")
                or item.get("displayName")
                or item.get("DisplayName")
                or item.get("title")
                or item.get("productName")
                or ""
            ).strip()
            if not name:
                continue

            brand = str(
                item.get("brand") or item.get("brandName") or item.get("Brand") or ""
            ).strip()
            pack_size = str(
                item.get("pack_size_text")
                or item.get("packSize")
                or item.get("packageSize")
                or item.get("PackageSize")
                or item.get("size")
                or item.get("sellingSize")
                or ""
            ).strip()

            was_price = _parse_float(
                item.get("was_price_aud")
                if item.get("was_price_aud") is not None
                else item.get(
                    "wasPrice",
                    item.get("WasPrice", item.get("originalPrice", item.get("regularPrice"))),
                )
            )
            if was_price is not None and was_price <= price_aud:
                was_price = None

            promo = str(item.get("specialType") or item.get("promotionType") or "").upper()
            on_special = (
                bool(
                    item.get(
                        "on_special",
                        item.get(
                            "isSpecial",
                            item.get("IsOnSpecial", item.get("onSpecial", False)),
                        ),
                    )
                )
                or promo in {"SPECIAL", "SPECIAL PRICE", "HALF PRICE", "HALF_PRICE"}
                or was_price is not None
            )

            unit_text = str(
                item.get("unit_price_display")
                or item.get("cupString")
                or item.get("CupString")
                or item.get("unitPriceString")
                or item.get("comparable")
                or ""
            ).strip()
            if not unit_text:
                raw_unit_price = _parse_float(
                    item.get("unit_price_aud")
                    if item.get("unit_price_aud") is not None
                    else item.get("unitPrice", item.get("cupPrice", item.get("CupPrice")))
                )
                raw_unit_measure = str(
                    item.get("unit_measure")
                    or item.get("unit")
                    or item.get("cupMeasure")
                    or item.get("CupMeasure")
                    or ""
                ).strip()
                if raw_unit_price is not None and raw_unit_measure:
                    unit_text = f"${raw_unit_price:.2f} / {raw_unit_measure}"

            unit_price_aud, unit_measure, unit_display = normalize_unit_price(
                unit_text,
                price_aud,
                pack_size or name,
            )

            in_stock_val = item.get(
                "in_stock",
                item.get(
                    "inStock",
                    item.get("IsInStock", item.get("available", item.get("availability", True))),
                ),
            )
            in_stock = bool(in_stock_val)

            image_url = (
                item.get("image_url")
                or item.get("imageUrl")
                or item.get("smallImageFile")
                or item.get("SmallImageFile")
                or item.get("image")
            )
            product_url = item.get("product_url") or item.get("productUrl") or item.get("url")

            results.append(
                ProductCandidate(
                    retailer=self.retailer,
                    product_id=product_id,
                    name=name,
                    brand=brand,
                    pack_size_text=pack_size,
                    price_aud=round(price_aud, 2),
                    was_price_aud=round(was_price, 2) if was_price is not None else None,
                    on_special=on_special,
                    unit_price_aud=unit_price_aud,
                    unit_measure=unit_measure,
                    unit_price_display=unit_display,
                    in_stock=in_stock,
                    image_url=str(image_url) if image_url else None,
                    product_url=str(product_url) if product_url else None,
                    source="apify",
                    promo_text=_first_text(item, _PROMO_TEXT_KEYS),
                    promo_ends_at=_first_text(item, _PROMO_END_KEYS) or None,
                    fetched_at=str(item.get("fetched_at") or item.get("scrapedAt") or fetched_at),
                )
            )
            if len(results) >= max(limit * 2, 10):
                break

        return results
