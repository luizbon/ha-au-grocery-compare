"""Product matcher and canonical unit-price normalizer."""

from __future__ import annotations

import re
from collections import Counter

from .const import RANKING_PACK_PRICE, RANKING_UNIT_PRICE
from .models import ProductCandidate, RetailerId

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

_WEIGHT_VOL_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:kg|g|ml|l)\b", re.IGNORECASE)
_COUNT_SIZE_RE = re.compile(r"\b\d+\s*(?:pack|pk|each|ea)\b", re.IGNORECASE)
_SINGLE_UNIT_PACK_RE = re.compile(r"\b1\s*(?:each|ea|pack|pk)\b", re.IGNORECASE)

# Retailer house-brand phrases that should never poison searches at competing chains
# unless the user explicitly typed them.
_RETAILER_BRAND_PHRASES: tuple[str, ...] = (
    "woolworths essentials",
    "woolworths select",
    "woolworths macro",
    "woolworths",
    "woolies",
    "coles bakery",
    "coles finest",
    "coles kitchen",
    "coles simply",
    "coles",
    "aldi",
)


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


def _ordered_tokens_without_size(text: str) -> list[str]:
    """Return ordered non-size, non-stop-word tokens from text."""
    stripped = _MULTIPACK_RE.sub(" ", text)
    stripped = _SINGLE_SIZE_RE.sub(" ", stripped)
    return [t for t in normalize_query(stripped).split() if t and t not in _STOP_WORDS]


def _query_tokens_without_size(text: str) -> set[str]:
    """Tokenize text while excluding pack-size tokens and common stop words."""
    return set(_ordered_tokens_without_size(text))


def _strip_phrase(text: str, phrase: str) -> str:
    """Remove a brand or retailer phrase case-insensitively on word boundaries."""
    cleaned = phrase.strip()
    if not cleaned:
        return text
    # First try exact phrase regex (handling punctuation/spaces flexibly)
    parts = [re.escape(part) for part in re.split(r"[\s\-]+", cleaned) if part]
    if not parts:
        return text
    pattern = r"(?i)(?<!\w)" + r"[\s\-]+".join(parts) + r"(?!\w)"
    return re.sub(pattern, " ", text)


def _format_pack_size_compact(raw: str) -> str:
    """Compact pack size strings like '2 l' or '700 g' into '2L' or '700g'."""
    cleaned = " ".join(raw.split())
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)", cleaned, re.IGNORECASE)
    if not match:
        return cleaned
    amount, unit = match.group(1), match.group(2).lower()
    if unit == "l":
        unit = "L"
    elif unit == "ml":
        unit = "mL"
    return f"{amount}{unit}"


def build_cross_store_query(typed_query: str | None, candidate: ProductCandidate) -> str:
    """Derive a clean, store-agnostic search query from a picked suggestion.

    Strips retailer names and unrequested private-label brands so searching competing
    supermarkets finds genuine equivalents while preserving the product's pack size.
    """
    raw_name = " ".join(candidate.name.split())
    typed = " ".join((typed_query or "").split())
    typed_tokens = set(normalize_query(typed).split())

    cleaned = raw_name
    brand = " ".join(candidate.brand.split())
    if brand:
        brand_tokens = set(normalize_query(brand).split())
        if brand_tokens and not (brand_tokens & typed_tokens):
            cleaned = _strip_phrase(cleaned, brand)

    for phrase in _RETAILER_BRAND_PHRASES:
        phrase_tokens = set(normalize_query(phrase).split())
        if phrase_tokens and not (phrase_tokens & typed_tokens):
            cleaned = _strip_phrase(cleaned, phrase)

    # Drop redundant count-pack qualifiers (e.g. '12 Pack') when a weight/volume size
    # (e.g. '700g') is already present, since competing chains often omit the count.
    if _WEIGHT_VOL_RE.search(cleaned) and _COUNT_SIZE_RE.search(cleaned):
        cleaned = _COUNT_SIZE_RE.sub(" ", cleaned)

    # Drop noise single-item suffixes like '1 Each' or '1 Pack'
    cleaned = _SINGLE_UNIT_PACK_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -\u2013,:;/")

    # Preserve pack size when candidate.name omitted it
    if parse_pack_size(cleaned) is None and candidate.pack_size_text:
        pack_text = candidate.pack_size_text.strip()
        if pack_text and not _SINGLE_UNIT_PACK_RE.fullmatch(pack_text):
            cleaned = f"{cleaned} {_format_pack_size_compact(pack_text)}".strip()

    if not _query_tokens_without_size(cleaned):
        return typed or raw_name
    return cleaned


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


def _same_noun(a: str, b: str) -> bool:
    """Return True if two tokens match directly or via simple singular/plural."""
    if a == b:
        return True
    if a.endswith("s") and len(a) > 2 and a[:-1] == b:
        return True
    return b.endswith("s") and len(b) > 2 and b[:-1] == a


def _within_unit_price_bonuses(
    bucket: list[tuple[int, ProductCandidate]], ranking_mode: str
) -> dict[str, float]:
    """Compute a small price bonus strictly within compatible units (never kg vs L vs ea)."""
    bonuses: dict[str, float] = {}
    if ranking_mode == RANKING_PACK_PRICE:
        groups: dict[str, list[tuple[float, str]]] = {
            "pack": [(c.effective_price_aud, c.product_id) for _, c in bucket]
        }
    else:
        groups = {}
        for _, cand in bucket:
            if cand.unit_measure and cand.effective_unit_price_aud is not None:
                groups.setdefault(cand.unit_measure, []).append(
                    (cand.effective_unit_price_aud, cand.product_id)
                )

    for entries in groups.values():
        if len(entries) < 2:
            continue
        prices = [price for price, _ in entries]
        low, high = min(prices), max(prices)
        span = high - low
        if span <= 1e-6:
            continue
        for price, pid in entries:
            # Cheapest within this exact unit_measure gets +6.0, priciest gets 0.0
            bonuses[pid] = round(6.0 * (high - price) / span, 3)
    return bonuses


def _dominant_unit_measure(bucket: list[tuple[int, ProductCandidate]]) -> str | None:
    """Identify the dominant unit_measure in a store's results if a strict majority agrees."""
    counts = Counter(
        cand.unit_measure for _, cand in bucket if cand.in_stock and cand.unit_measure is not None
    )
    if not counts:
        return None
    total = sum(counts.values())
    unit, count = counts.most_common(1)[0]
    if count >= 2 and count / total > 0.5:
        return unit
    return None


def rank_suggestions(
    query: str,
    candidates: list[ProductCandidate],
    ranking_mode: str,
    limit: int,
) -> list[ProductCandidate]:
    """Rank typeahead suggestions by native relevance, head-noun match, and unit-safe pricing.

    Preserves each retailer's native search relevance, never compares unit prices across
    incompatible unit measures (kg vs L vs ea), and interleaves stores evenly so one chain
    cannot crowd out the other.
    """
    if limit <= 0 or not candidates:
        return []

    by_store: dict[RetailerId, list[tuple[int, ProductCandidate]]] = {}
    seen: set[tuple[RetailerId, str]] = set()
    for cand in candidates:
        key = (cand.retailer, cand.product_id)
        if key in seen:
            continue
        seen.add(key)
        bucket = by_store.setdefault(cand.retailer, [])
        bucket.append((len(bucket), cand))

    norm_q = normalize_query(query)
    words = norm_q.split()
    non_size_query_words = _ordered_tokens_without_size(query)
    query_head = non_size_query_words[-1] if non_size_query_words else (words[-1] if words else "")
    query_size = parse_pack_size(query)

    scored_buckets: list[tuple[float, str, list[ProductCandidate]]] = []
    for store, bucket in by_store.items():
        price_bonuses = _within_unit_price_bonuses(bucket, ranking_mode)
        dominant_unit = _dominant_unit_measure(bucket)

        scored: list[tuple[float, int, str, ProductCandidate]] = []
        for native_pos, cand in bucket:
            # 1. Native provider search rank (reciprocal rank, strong relevance signal)
            native_score = 35.0 * (3.0 / (3.0 + native_pos))

            # 2. Exact & prefix word matching
            cand_words = normalize_query(f"{cand.brand} {cand.name} {cand.pack_size_text}").split()
            cand_word_set = set(cand_words)
            if words:
                exact_hits = sum(1 for w in words if any(_same_noun(w, cw) for cw in cand_word_set))
                prefix_hits = sum(1 for w in words if any(cw.startswith(w) for cw in cand_words))
                token_score = 24.0 * (exact_hits / len(words)) + 16.0 * (prefix_hits / len(words))
                if prefix_hits == len(words):
                    token_score += 8.0
            else:
                token_score = 0.0

            # 3. Head-noun match: grocery staples put the product noun at the end before pack size
            # (e.g. 'Full Cream Milk 2L' ends with 'milk'; 'Bread & Butter Pickles' ends with 'pickles')
            head_score = 0.0
            cand_name_words = _ordered_tokens_without_size(cand.name)
            if query_head and cand_name_words:
                last_word = cand_name_words[-1]
                if _same_noun(query_head, last_word):
                    head_score = 18.0
                elif last_word.startswith(query_head):
                    head_score = 14.0
                elif len(cand_name_words) >= 2 and (
                    _same_noun(query_head, cand_name_words[-2])
                    or cand_name_words[-2].startswith(query_head)
                ):
                    head_score = 10.0

            # 4. Pack-size match when user typed a size (e.g. 'milk 2l')
            size_score = 0.0
            if query_size is not None:
                cand_size = parse_pack_size(cand.pack_size_text) or parse_pack_size(cand.name)
                if cand_size is not None:
                    q_amt, q_unit = query_size
                    c_amt, c_unit = cand_size
                    if q_unit == c_unit and abs(q_amt - c_amt) <= max(0.01, q_amt * 0.02):
                        size_score = 22.0
                    else:
                        size_score = -10.0

            # 5. Category unit consistency (keeps Egg Nog [L] / Milk Chocolate [kg] below Milk [L] / Eggs [kg])
            unit_consistency = 10.0 if dominant_unit and cand.unit_measure == dominant_unit else 0.0

            # 6. Stock availability & within-same-unit price bonus
            stock_score = 15.0 if cand.in_stock else -20.0
            price_bonus = price_bonuses.get(cand.product_id, 0.0)

            total = round(
                native_score
                + token_score
                + head_score
                + size_score
                + unit_consistency
                + stock_score
                + price_bonus,
                4,
            )
            scored.append((total, native_pos, cand.name, cand))

        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        top_score = scored[0][0]
        scored_buckets.append((top_score, str(store), [item[3] for item in scored]))

    # Order stores by their strongest match, then interleave round-robin for balanced diversity
    scored_buckets.sort(key=lambda item: (-item[0], item[1]))
    queues = [bucket for _, _, bucket in scored_buckets]
    interleaved: list[ProductCandidate] = []
    idx = 0
    while len(interleaved) < limit:
        added_any = False
        for queue in queues:
            if idx < len(queue):
                interleaved.append(queue[idx])
                added_any = True
                if len(interleaved) >= limit:
                    break
        if not added_any:
            break
        idx += 1

    return interleaved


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
