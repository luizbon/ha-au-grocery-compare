"""Base abstractions, throttling, and safe HTTP helpers for price providers."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import aiohttp

from ..const import DEFAULT_REQUEST_TIMEOUT_SECONDS, DEFAULT_THROTTLE_SECONDS, VERSION
from ..models import ProductCandidate, RetailerId

DEFAULT_HEADERS: dict[str, str] = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-AU,en;q=0.9",
    "User-Agent": f"HomeAssistant-AUGroceryCompare/{VERSION} (+https://github.com/luizbon/ha-au-grocery-compare)",
}

_BOT_CHALLENGE_MARKERS: tuple[str, ...] = (
    "incapsula",
    "imperva",
    "cloudflare",
    "verify you are human",
    "captcha",
    "akamai",
    "errors.edgesuite.net",
    "access denied",
    "cf-challenge",
    "bot protection",
)

BYO_HINT = "configure Apify or Custom REST in Options Flow"


def redact_secret(text: str, secret: str | None) -> str:
    """Remove any occurrence of a secret token from error or diagnostic text."""
    if not secret or not text:
        return text
    return text.replace(secret, "**REDACTED**")


@dataclass(slots=True)
class ProviderResult:
    """Outcome of a single retailer search call."""

    retailer: RetailerId
    status: str  # ok | blocked | rate_limited | error
    candidates: list[ProductCandidate] = field(default_factory=list)
    error: str | None = None
    source: str = "direct"  # direct | byo
    pricing_scope: str = "postcode"  # postcode | national


class PriceProvider(Protocol):
    """Protocol implemented by every grocery price provider."""

    retailer: RetailerId

    async def search(self, query: str, postcode: str, limit: int) -> ProviderResult:
        """Search products for a grocery query."""


class RetailerThrottler:
    """Polite per-retailer rate limiter enforcing a minimum interval between requests."""

    def __init__(self, min_interval_seconds: float = DEFAULT_THROTTLE_SECONDS) -> None:
        self._min_interval = max(0.0, float(min_interval_seconds))
        self._lock = asyncio.Lock()
        self._last_request_monotonic: float | None = None

    @property
    def min_interval_seconds(self) -> float:
        """Return configured minimum interval in seconds."""
        return self._min_interval

    async def wait(self) -> None:
        """Wait until the next request slot is permitted."""
        async with self._lock:
            now = time.monotonic()
            if self._last_request_monotonic is not None and self._min_interval > 0:
                elapsed = now - self._last_request_monotonic
                remaining = self._min_interval - elapsed
                if remaining > 0:
                    await asyncio.sleep(remaining)
            self._last_request_monotonic = time.monotonic()


def looks_like_bot_challenge(body_text: str, content_type: str = "") -> bool:
    """Detect anti-bot challenge HTML so we back off cleanly without evasion."""
    lowered = body_text[:4096].lower()
    if any(marker in lowered for marker in _BOT_CHALLENGE_MARKERS):
        return True
    return "text/html" in content_type.lower() and "<html" in lowered


async def fetch_text_safely(
    session: aiohttp.ClientSession,
    retailer: RetailerId,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    throttler: RetailerThrottler | None = None,
    timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    source: str = "direct",
    pricing_scope: str = "postcode",
) -> tuple[tuple[str, str] | None, ProviderResult | None]:
    """Perform a polite GET request returning (body_text, content_type) or an error ProviderResult."""
    if throttler is not None:
        await throttler.wait()

    merged_headers = {**DEFAULT_HEADERS, **(headers or {})}
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    try:
        async with session.get(
            url,
            params=params,
            headers=merged_headers,
            timeout=timeout,
        ) as resp:
            if resp.status == 403:
                return None, ProviderResult(
                    retailer=retailer,
                    status="blocked",
                    error=f"HTTP 403 Forbidden (blocked by retailer edge protection; {BYO_HINT})",
                    source=source,
                    pricing_scope=pricing_scope,
                )
            if resp.status == 429:
                return None, ProviderResult(
                    retailer=retailer,
                    status="rate_limited",
                    error="HTTP 429 Too Many Requests",
                    source=source,
                    pricing_scope=pricing_scope,
                )
            if resp.status >= 400:
                return None, ProviderResult(
                    retailer=retailer,
                    status="error",
                    error=f"HTTP {resp.status}",
                    source=source,
                    pricing_scope=pricing_scope,
                )

            content_type = resp.headers.get("Content-Type", "")
            body_text = await resp.text()
            return (body_text, content_type), None

    except TimeoutError:
        return None, ProviderResult(
            retailer=retailer,
            status="error",
            error=f"Request timed out after {timeout_seconds:.1f}s",
            source=source,
            pricing_scope=pricing_scope,
        )
    except aiohttp.ClientError as err:
        return None, ProviderResult(
            retailer=retailer,
            status="error",
            error=f"Network error: {type(err).__name__}",
            source=source,
            pricing_scope=pricing_scope,
        )


async def fetch_json_safely(
    session: aiohttp.ClientSession,
    retailer: RetailerId,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    throttler: RetailerThrottler | None = None,
    timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    source: str = "direct",
    pricing_scope: str = "postcode",
) -> tuple[Any | None, ProviderResult | None]:
    """Perform a polite GET request and classify errors/blocks without retrying challenges.

    Returns (parsed_json, None) on success or (None, ProviderResult) on failure/block.
    """
    text_and_ct, err_result = await fetch_text_safely(
        session,
        retailer,
        url,
        params=params,
        headers=headers,
        throttler=throttler,
        timeout_seconds=timeout_seconds,
        source=source,
        pricing_scope=pricing_scope,
    )
    if err_result is not None or text_and_ct is None:
        return None, err_result

    body_text, content_type = text_and_ct
    if looks_like_bot_challenge(body_text, content_type):
        return None, ProviderResult(
            retailer=retailer,
            status="blocked",
            error=f"Bot challenge or HTML interstitial returned ({BYO_HINT})",
            source=source,
            pricing_scope=pricing_scope,
        )

    try:
        data = json.loads(body_text)
    except json.JSONDecodeError as err:
        return None, ProviderResult(
            retailer=retailer,
            status="error",
            error=f"Invalid JSON payload: {err.msg}",
            source=source,
            pricing_scope=pricing_scope,
        )
    return data, None
