"""Product matcher and canonical unit-price normalizer."""

from __future__ import annotations

import re

from .const import RANKING_PACK_PRICE, RANKING_UNIT_PRICE
from .models import ProductCandidate

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_MULTIPACK_RE = re.compile(
    r"(?P<count>\d+)\s*[x\u00d7]\s*(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>kg|g|ml|l|sheets?|pack|pk|ea)\b",
    re.IGNORECASE,
)

_SINGLE_SIZE_RE = re.compile(
    r"(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>kg|g|ml|l|sheets?|pack|pk|ea)\b",
    re.IGNORECASE,
)

_UNIT_PRICE_RE = re.compile(
    r"\$\s*(?P<price>\d+(?:\.\d+)?)\s*(?:/|per)\s*(?P<qty>\d+(?:\.\d+)?)?\s*"
    r"(?P<unit>kg|g|ml|l|sheets?|ea|each|pack|pk|unit|item)\b",
    re.IGNORECASE,
)

_STOP_WORDS = frozenset({"the", "a", "an", "and", "with", "of", "for", "in", "by"})


def normalize_query(text: str) -> str:
    """Normalize a user item query into a stable lowercase key."""
    cleaned = _NON_ALNUM_RE.sub(" ", text.lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def _to_canonical_unit(amount: float, raw_unit: str) -> tuple[float, str] | None:
    """Convert raw unit and amount into canonical units (kg, L, ea, 100 sheets)."""
    if amount <= 0:
        return None
    u = raw_unit.lower()
    if u == "kg":
        return amount, "kg"
    if u == "g":
        return amount / 1000.0, "kg"
    if u == "l":
        return amount, "L"
    if u == "ml":
        return amount / 1000.0, "L"
    if u in {"sheet", "sheets"}:
        return amount / 100.0, "100 sheets"
    if u in {"ea", "each", "pack", "pk", "unit", "item"}:
        return amount, "ea"
    return None


def parse_pack_size(text: str | None) -> tuple[float, str] | None:
    """Extract canonical pack quantity and unit from text like '2L', '6 x 250mL', '12pk'."""
    if not text:
        return None
    multi = _MULTIPACK_RE.search(text)
    if multi:
        count = float(multi.group("count"))
        amount = float(multi.group("amount"))
        return _to_canonical_unit(count * amount, multi.group("unit"))

    single = _SINGLE_SIZE_RE.search(text)
    if single:
        amount = float(single.group("amount"))
        return _to_canonical_unit(amount, single.group("unit"))

    return None


def format_unit_price_display(unit_price: float, unit_measure: str) -> str:
    """Format canonical unit price consistently for display."""
    return f"${unit_price:.2f} / {unit_measure}"


def normalize_unit_price(
    unit_price_text: str | None,
    price_aud: float,
    pack_size_text: str | None,
) -> tuple[float | None, str | None, str]:
    """Normalize retailer unit-price string or pack size into canonical $/unit."""
    if unit_price_text:
        match = _UNIT_PRICE_RE.search(unit_price_text)
        if match:
            raw_price = float(match.group("price"))
            qty = float(match.group("qty")) if match.group("qty") else 1.0
            canonical = _to_canonical_unit(qty, match.group("unit"))
            if canonical and canonical[0] > 0:
                canonical_qty, canonical_unit = canonical
                unit_price = round(raw_price / canonical_qty, 4)
                return (
                    unit_price,
                    canonical_unit,
                    format_unit_price_display(unit_price, canonical_unit),
                )

    parsed_pack = parse_pack_size(pack_size_text)
    if parsed_pack and price_aud > 0:
        canonical_qty, canonical_unit = parsed_pack
        if canonical_qty > 0:
            unit_price = round(price_aud / canonical_qty, 4)
            return (
                unit_price,
                canonical_unit,
                format_unit_price_display(unit_price, canonical_unit),
            )

    return None, None, ""


def _query_tokens_without_size(text: str) -> set[str]:
    """Tokenize text while excluding pack-size tokens and common stop words."""
    stripped = _MULTIPACK_RE.sub(" ", text)
    stripped = _SINGLE_SIZE_RE.sub(" ", stripped)
    tokens = {t for t in normalize_query(stripped).split() if t and t not in _STOP_WORDS}
    return tokens


def _candidate_tokens(candidate: ProductCandidate) -> set[str]:
    """Extract normalized tokens from candidate name and brand."""
    combined = f"{candidate.brand} {candidate.name}"
    return _query_tokens_without_size(combined)


def _score_candidate(
    query: str,
    query_tokens: set[str],
    query_size: tuple[float, str] | None,
    candidate: ProductCandidate,
) -> float:
    """Compute deterministic relevance score combining tokens, pack size, and stock."""
    cand_tokens = _candidate_tokens(candidate)
    if query_tokens:
        overlap = len(query_tokens & cand_tokens) / len(query_tokens)
        token_score = overlap * 100.0
        if query_tokens <= cand_tokens:
            token_score += 10.0
    else:
        token_score = 50.0

    size_score = 0.0
    if query_size is not None:
        cand_size = parse_pack_size(candidate.pack_size_text) or parse_pack_size(candidate.name)
        if cand_size is not None:
            q_amt, q_unit = query_size
            c_amt, c_unit = cand_size
            if q_unit == c_unit and abs(q_amt - c_amt) <= max(0.01, q_amt * 0.02):
                size_score = 40.0
            else:
                size_score = -15.0

    stock_score = 25.0 if candidate.in_stock else -25.0
    # Small exact-phrase bonus if normalized query appears verbatim
    norm_q = normalize_query(query)
    phrase_bonus = 5.0 if norm_q and norm_q in normalize_query(candidate.name) else 0.0

    return round(token_score + size_score + stock_score + phrase_bonus, 2)


def _tie_break_price(candidate: ProductCandidate, ranking_mode: str) -> float:
    """Select comparison price for breaking equal-relevance ties."""
    if ranking_mode == RANKING_PACK_PRICE:
        return candidate.price_aud
    if candidate.unit_price_aud is not None:
        return candidate.unit_price_aud
    return candidate.price_aud


def rank_suggestions(
    query: str,
    candidates: list[ProductCandidate],
    ranking_mode: str,
    limit: int,
) -> list[ProductCandidate]:
    """Rank typeahead products by how many typed words they start with, then by price."""
    words = normalize_query(query).split()
    unique = {(c.retailer, c.product_id): c for c in candidates}

    def sort_key(c: ProductCandidate) -> tuple[int, bool, float, float, str]:
        tokens = normalize_query(f"{c.brand} {c.name} {c.pack_size_text}").split()
        matched = sum(any(t.startswith(word) for t in tokens) for word in words)
        unit = c.effective_unit_price_aud
        compared = (
            unit
            if ranking_mode != RANKING_PACK_PRICE and unit is not None
            else c.effective_price_aud
        )
        return (-matched, not c.in_stock, compared, c.effective_price_aud, c.name)

    return sorted(unique.values(), key=sort_key)[:limit]


def rank_candidates(
    query: str,
    candidates: list[ProductCandidate],
    ranking_mode: str = RANKING_UNIT_PRICE,
    pinned_product_id: str | None = None,
    pinned_snapshot: ProductCandidate | None = None,
    max_candidates: int = 5,
) -> tuple[ProductCandidate | None, list[ProductCandidate]]:
    """Rank retailer candidates deterministically and honor pinned SKU preferences."""
    # Deduplicate by product_id keeping first occurrence
    seen: set[str] = set()
    unique: list[ProductCandidate] = []
    for cand in candidates:
        if cand.product_id not in seen:
            seen.add(cand.product_id)
            unique.append(cand)

    query_tokens = _query_tokens_without_size(query)
    query_size = parse_pack_size(query)

    ranked = sorted(
        unique,
        key=lambda c: (
            -_score_candidate(query, query_tokens, query_size, c),
            _tie_break_price(c, ranking_mode),
            c.price_aud,
            c.product_id,
        ),
    )

    if pinned_product_id:
        pinned_live = next((c for c in ranked if c.product_id == pinned_product_id), None)
        if pinned_live is not None:
            ranked = [pinned_live, *[c for c in ranked if c.product_id != pinned_product_id]]
        elif pinned_snapshot is not None:
            fallback = pinned_snapshot.as_cached()
            ranked = [fallback, *ranked]

    top = ranked[: max(1, max_candidates)]
    best = top[0] if top else None
    return best, top
