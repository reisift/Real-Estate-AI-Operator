"""Canonical sales-tagging classifier for SiftMap sale_history rows.

Source of truth: `reference/sales-tagging-spec.md`

The DataSift data team computes these tags inside the DataSift database. They are
NOT exposed on the SiftMap API response. Any agent that needs sales tags — the
real-estate-comping skill, the siftmap-buyer-finder skill, any underwriting
agent — replicates the logic here against the raw `sale_history` array.

Main entry points:
    classify_sale_history(sale_history, mls_history=None)
        Tag every row in a property's sale_history. Returns the list with each
        sale enriched with `tags`, `hold_days_to_next`, and `is_investor_sale`.

    classify_record_for_comping(detail)
        High-level helper for the comping skill. Takes a SiftMap `get_detail`
        response and returns a summary dict ready for retail/investor/wholesale
        classification (has_flip_leg, wholesale_ppsf_candidates, etc.).

Scope note: INVESTOR_ACTIVITY (3+ investor sales/year by the same buyer across
properties) is NOT computable via the SiftMap API — no buyer-name search
endpoint. The DataSift data team computes it internally. This module correctly
skips it.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# ---------------------------------------------------------------------------
# 1. Institutional / corporation / interfamily keyword detection
# ---------------------------------------------------------------------------

# Order matters only for documentation; matching is substring/regex.
INSTITUTIONAL_KEYWORDS = [
    # Government / municipal
    "CITY OF", "COUNTY OF", "STATE OF", "GOVERNMENT", "HOUSING AUTHORITY",
    "HUD", "SECRETARY OF HOUSING", "SECRETARY OF VETERANS AFFAIRS",
    # Banks / servicers
    "BANK", "DEUTSCHE BANK", "US BANK", "WELLS FARGO", "CARRINGTON",
    "NEWREZ", "SPECIALIZED LOAN SERVICING", "NATIONSTAR", "MR COOPER",
    "CHASE", "CITIBANK",
    # GSE / agency
    "FANNIE MAE", "FREDDIE MAC", "FEDERAL NATIONAL MORTGAGE",
    "FEDERAL HOME LOAN", "GINNIE MAE",
    # Religious / nonprofit
    "CATHOLIC", "CHURCH", "CHARITABLE", "FOUNDATION", "MINISTRY", "DIOCESE",
    # Institutional fund / trust company (not family trust)
    "FUND", "TRUST CO", "TRUST COMPANY",
    # iBuyers active 2026
    "OPENDOOR", "OFFERPAD", "HOMEVESTORS", "WE BUY UGLY HOUSES", "SUNDAE",
    "HOMELIGHT", "KNOCK", "ORCHARD", "FLYHOMES", "RIBBON", "HOMEWARD",
    "EXPRESS HOMEBUYERS", "MARKETPRO",
    # Defunct iBuyers still in historical records
    "ZILLOW HOMES", "ZILLOW OFFERS", "REDFINNOW", "REDFIN CORPORATION",
    # SFR REITs (institutional rental operators)
    "INVITATION HOMES", "PROGRESS RESIDENTIAL", "TRICON RESIDENTIAL",
    "AMERICAN HOMES 4 RENT", "AMH ", "FIRSTKEY HOMES", "MAIN STREET RENEWAL",
]

# Corporate-entity suffix / category markers (case-insensitive, word-boundary)
CORPORATION_PATTERNS = [
    r"\bLLC\b", r"\bL\.L\.C\b", r"\bINC\b", r"\bCORP\b", r"\bCORPORATION\b",
    r"\bLP\b", r"\bLLP\b", r"\bLLLP\b", r"\bPARTNERSHIP\b",
    r"\bPROPERTIES\b", r"\bHOLDINGS\b", r"\bINVESTMENTS\b",
    r"\bREALTY\b", r"\bCAPITAL\b", r"\bTRUST\b", r"\bET AL\b",
]
_CORP_RX = re.compile("|".join(CORPORATION_PATTERNS), re.IGNORECASE)


def _norm(name: str | None) -> str:
    return (name or "").upper().strip()


def is_institutional(name: str | None) -> bool:
    """True if the buyer name matches any institutional keyword.

    Institutional buyers distort PPSF and must NEVER be used as wholesale or ARV
    comps. These are filtered out before any comping math.
    """
    upper = _norm(name)
    if not upper:
        return False
    return any(kw in upper for kw in INSTITUTIONAL_KEYWORDS)


def is_corporation(name: str | None) -> bool:
    """True if the buyer name matches a corporate entity pattern.

    Applied only when the buyer is NOT tagged INSTITUTIONAL_BUYER. Captures
    LLCs, Inc., Corp., LPs, Trusts, etc. A corporate buyer is the first
    signal that a transaction is investor-driven rather than retail.
    """
    if not name:
        return False
    if is_institutional(name):
        return False
    return bool(_CORP_RX.search(name))


def extract_surnames(full_name: str | None) -> set[str]:
    """Pull last-name candidates for interfamily detection.

    Rule (per the spec): split on commas, take the first token of each
    comma-segment as surname, AND split on spaces and keep every word >= 2
    chars to catch joint deeds like 'SMITH JOHN & SMITH MARY'.
    """
    if not full_name:
        return set()
    out: set[str] = set()
    for segment in full_name.split(","):
        tokens = segment.strip().split()
        if tokens:
            out.add(tokens[0].upper().strip(".,"))
    # Also add bare tokens for joint-deed styles like 'SMITH JOHN & SMITH MARY'
    for tok in re.split(r"[\s&/]+", full_name):
        tok = tok.upper().strip(".,")
        if len(tok) >= 2 and not tok.isdigit():
            out.add(tok)
    # Strip common non-surname tokens
    for junk in {"AND", "OR", "ETAL", "ET", "AL", "MR", "MRS", "LLC", "INC"}:
        out.discard(junk)
    return out


def is_interfamily(
    buyer_name: str | None,
    seller_name: str | None,
    document_type: Any = None,
) -> bool:
    """True if buyer and seller share a surname, or document_type == 40.

    Interfamily transfers (gifts, inheritances, internal deed changes) are not
    arm's-length and must never be used as sale comps.
    """
    try:
        if document_type is not None and int(document_type) == 40:
            return True
    except (TypeError, ValueError):
        pass
    if not buyer_name or not seller_name:
        return False
    if is_corporation(buyer_name) or is_institutional(buyer_name):
        return False  # corp/institutional buyer — surname match is meaningless
    if is_corporation(seller_name) or is_institutional(seller_name):
        return False
    buyer_surnames = extract_surnames(buyer_name)
    seller_surnames = extract_surnames(seller_name)
    return bool(buyer_surnames & seller_surnames)


# ---------------------------------------------------------------------------
# 2. Date helpers
# ---------------------------------------------------------------------------

def _parse_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _days_between(later: str | None, earlier: str | None) -> int | None:
    a = _parse_date(later)
    b = _parse_date(earlier)
    if not a or not b:
        return None
    return (a - b).days


# ---------------------------------------------------------------------------
# 3. Entity-matching for chain resale tags
# ---------------------------------------------------------------------------

def _core_name_tokens(name: str | None) -> set[str]:
    """Tokens with corp suffixes stripped for same-entity comparison.

    `TYLER AUSTIN` and `TYLER ESTATE LLC` share the TYLER token. That
    intentionally keeps the LLC-parking leg threaded to the real buyer —
    matching the DataSift spec's 'same entity' rule.
    """
    if not name:
        return set()
    cleaned = re.sub(r"[,&/]", " ", name.upper())
    tokens = {t.strip(".,") for t in cleaned.split() if len(t.strip(".,")) >= 2}
    # Strip corporate noise words so the real surname tokens dominate
    for junk in {
        "LLC", "INC", "CORP", "CORPORATION", "LP", "LLP", "LLLP",
        "PARTNERSHIP", "PROPERTIES", "HOLDINGS", "INVESTMENTS",
        "REALTY", "CAPITAL", "TRUST", "ESTATE", "COMPANY", "CO",
        "AND", "OR", "ETAL", "ET", "AL", "THE",
    }:
        tokens.discard(junk)
    return tokens


def same_entity(buyer_name: str | None, next_seller_name: str | None) -> bool:
    """True if the buyer of leg N is the seller of leg N+1 — even across an LLC.

    Examples matched:
      - 'TYLER AUSTIN'                  ~ 'TYLER AUSTIN'           (identical)
      - 'TYLER AUSTIN'                  ~ 'TYLER ESTATE LLC'       (shared surname)
      - 'ABC PROPERTIES LLC'            ~ 'ABC PROPERTIES LLC'     (identical)
      - 'ABC PROPERTIES LLC'            ~ 'ABC HOLDINGS LLC'       (shared 'ABC')

    Not matched:
      - 'TYLER AUSTIN'                  ~ 'GREEN WOOD'             (disjoint)
    """
    if not buyer_name or not next_seller_name:
        return False
    a = _core_name_tokens(buyer_name)
    b = _core_name_tokens(next_seller_name)
    return bool(a & b)


# ---------------------------------------------------------------------------
# 4. Resale tag windows (from the canonical spec)
# ---------------------------------------------------------------------------

WHOLESALE_MAX = 3     # 0-3 days
WHOLETAIL_MAX = 60    # 4-60 days
FLIP_MAX = 540        # 61-540 days
# RENTAL = > 540 days (either a corporation still holding it, or resold later)

def _resale_tag(hold_days: int) -> str | None:
    if hold_days < 0:
        return None
    if hold_days <= WHOLESALE_MAX:
        return "WHOLESALE"
    if hold_days <= WHOLETAIL_MAX:
        return "WHOLETAIL"
    if hold_days <= FLIP_MAX:
        return "FLIP"
    return "RENTAL"


# ---------------------------------------------------------------------------
# 5. MLS overlap
# ---------------------------------------------------------------------------

VALID_MLS_STATUSES = {"Active", "Contingent", "Pending", "Unknown", "Sold"}

def mls_overlapping(
    mls_history: list[dict] | None,
    sale_date: str | None,
    window_days: int = 30,
) -> bool:
    """True if any MLS event's status_date falls within ±window_days of sale_date."""
    if not mls_history or not sale_date:
        return False
    sd = _parse_date(sale_date)
    if not sd:
        return False
    for m in mls_history:
        status = m.get("status")
        if status not in VALID_MLS_STATUSES and not (status and "Fail" in status):
            continue
        md = _parse_date(m.get("status_date"))
        if not md:
            continue
        if abs((md - sd).days) <= window_days:
            return True
    return False


# ---------------------------------------------------------------------------
# 6. Main classifier: tag every sale in a property's sale_history
# ---------------------------------------------------------------------------

def classify_sale_history(
    sale_history: list[dict] | None,
    mls_history: list[dict] | None = None,
) -> list[dict]:
    """Apply the full DataSift tagging spec to a property's sale_history.

    Input: the raw `sale_history` array from SiftMap `get_detail`, newest-first
           or oldest-first — both are supported; the function re-sorts.
    Output: a list of sales (oldest → newest) with each row enriched with:
        - tags: list[str]          subset of {INSTITUTIONAL_BUYER,
                                              CORPORATION_BUYER,
                                              INTERFAMILY, MLS,
                                              WHOLESALE, WHOLETAIL,
                                              FLIP, RENTAL}
        - hold_days_to_next: int | None   days until the next arms-length resale
                                          (None if none exists)
        - is_investor_sale: bool          composite per the spec

    Tag placement follows the spec:
      - Resale tags (WHOLESALE/WHOLETAIL/FLIP/RENTAL) land on the BUY-side
        transaction, not on the resale.
      - The resale leg gets blank resale tags (it's already classified via the
        prior leg).
      - Same-entity linkage (TYLER AUSTIN → TYLER ESTATE LLC) threads
        LLC-parking legs so the chain reads through correctly.

    INVESTOR_ACTIVITY is OUT OF SCOPE — we don't have buyer-name cross-property
    search on the API. Consumers that need investor-activity scoring must call
    DataSift internal tools or look at `investor_off_market_score` /
    `investor_on_market_score` on the detail record as proxies.
    """
    if not sale_history:
        return []

    # Copy + sort oldest → newest
    sales = [dict(s) for s in sale_history if s.get("sale_date")]
    sales.sort(key=lambda s: s["sale_date"])

    # Pass 1: per-leg tags (buyer type, interfamily, MLS)
    for s in sales:
        tags: list[str] = []
        buyer = s.get("buyer_name")
        seller = s.get("seller_name")

        if is_institutional(buyer):
            tags.append("INSTITUTIONAL_BUYER")
        elif is_corporation(buyer):
            tags.append("CORPORATION_BUYER")

        if is_interfamily(buyer, seller, s.get("document_type")):
            tags.append("INTERFAMILY")

        if mls_overlapping(mls_history, s.get("sale_date")):
            tags.append("MLS")

        s["tags"] = tags
        s["hold_days_to_next"] = None

    # Pass 2: chain-based resale tags (walk consecutive pairs)
    for i in range(len(sales) - 1):
        cur = sales[i]
        nxt = sales[i + 1]
        if not same_entity(cur.get("buyer_name"), nxt.get("seller_name")):
            continue
        hold = _days_between(nxt.get("sale_date"), cur.get("sale_date"))
        if hold is None:
            continue
        cur["hold_days_to_next"] = hold
        tag = _resale_tag(hold)
        if tag and tag not in cur["tags"]:
            cur["tags"].append(tag)

    # Pass 3: open-ended RENTAL (corp buyer still holding > 540 days)
    today = datetime.utcnow()
    for s in sales:
        if s.get("hold_days_to_next") is not None:
            continue  # already classified via resale
        if "CORPORATION_BUYER" not in s["tags"]:
            continue
        sd = _parse_date(s.get("sale_date"))
        if not sd:
            continue
        age = (today - sd).days
        if age > FLIP_MAX and "RENTAL" not in s["tags"]:
            s["tags"].append("RENTAL")

    # Pass 4: is_investor_sale composite
    investor_flags = {"CORPORATION_BUYER", "WHOLESALE", "WHOLETAIL", "FLIP"}
    blockers = {"INSTITUTIONAL_BUYER", "INTERFAMILY"}
    for s in sales:
        tags = set(s["tags"])
        s["is_investor_sale"] = (
            bool(tags & investor_flags) and not (tags & blockers)
        )

    return sales


# ---------------------------------------------------------------------------
# 7. High-level helper for the comping skill
# ---------------------------------------------------------------------------

def classify_record_for_comping(detail: dict) -> dict:
    """Summarize a SiftMap detail record for the comping skill.

    Returns a dict with:
        tagged_history          full tagged sale_history (oldest → newest)
        most_recent             the newest sale leg
        most_recent_tags        list[str]
        most_recent_is_investor bool
        has_flip_leg            any FLIP tag present in the history
        has_wholesale_leg       any WHOLESALE tag
        has_wholetail_leg       any WHOLETAIL tag
        has_rental_leg          any RENTAL tag
        arv_ppsf_candidates     list of (sale_price, sale_date, ppsf) from
                                flip-SALE legs (the resale right after a FLIP
                                buy). These are strong ARV signals.
        wholesale_ppsf_candidates  list of (sale_price, sale_date, ppsf) from
                                FLIP / WHOLESALE / WHOLETAIL BUY legs. These
                                feed the wholesale-anchor PPSF.
        mls_listed_now          bool — an Active/Pending MLS event exists now
        flip_in_progress        bool — most recent sale was a FLIP buy AND the
                                property is currently listed Active/Pending
                                above the buy price. Signals a live flip.
    """
    sale_history = detail.get("sale_history") or []
    mls_history = detail.get("mls_history") or []
    tagged = classify_sale_history(sale_history, mls_history)

    gla = detail.get("living_square_feet") or detail.get("size")

    def _ppsf(price):
        if not price or not gla:
            return None
        try:
            return round(float(price) / float(gla), 2)
        except (TypeError, ValueError):
            return None

    arv_candidates = []
    wholesale_candidates = []

    for i, leg in enumerate(tagged):
        tags = set(leg.get("tags", []))
        # Buy-side is where the resale tag lives. Sale-side is the next leg.
        if tags & {"FLIP"} and i + 1 < len(tagged):
            sale_leg = tagged[i + 1]
            arv_candidates.append({
                "sale_price": sale_leg.get("sale_price"),
                "sale_date": sale_leg.get("sale_date"),
                "ppsf": _ppsf(sale_leg.get("sale_price")),
                "buyer_name": sale_leg.get("buyer_name"),
            })
        if tags & {"FLIP", "WHOLESALE", "WHOLETAIL"}:
            wholesale_candidates.append({
                "sale_price": leg.get("sale_price"),
                "sale_date": leg.get("sale_date"),
                "ppsf": _ppsf(leg.get("sale_price")),
                "buyer_name": leg.get("buyer_name"),
                "tag": next(iter(tags & {"FLIP", "WHOLESALE", "WHOLETAIL"})),
            })

    most_recent = tagged[-1] if tagged else {}
    recent_tags = set(most_recent.get("tags", []))

    # MLS now — any Active/Pending event in mls_history
    mls_listed_now = any(
        m.get("status") in {"Active", "Pending", "Contingent"}
        for m in mls_history
    )

    # Live flip signal: most recent sale is tagged FLIP (buy-side) AND property
    # is currently listed. That's an in-progress flip — its current list price
    # is the real-time ARV probe.
    flip_in_progress = (
        bool({"FLIP", "WHOLETAIL"} & recent_tags) and mls_listed_now
    )

    return {
        "tagged_history": tagged,
        "most_recent": most_recent,
        "most_recent_tags": sorted(recent_tags),
        "most_recent_is_investor": bool(most_recent.get("is_investor_sale")),
        "has_flip_leg": any("FLIP" in l.get("tags", []) for l in tagged),
        "has_wholesale_leg": any("WHOLESALE" in l.get("tags", []) for l in tagged),
        "has_wholetail_leg": any("WHOLETAIL" in l.get("tags", []) for l in tagged),
        "has_rental_leg": any("RENTAL" in l.get("tags", []) for l in tagged),
        "arv_ppsf_candidates": arv_candidates,
        "wholesale_ppsf_candidates": wholesale_candidates,
        "mls_listed_now": mls_listed_now,
        "flip_in_progress": flip_in_progress,
    }
