"""
comps.py — SiftMap three-stage comps for one address (Roma).

Narrow-first waterfall (neighborhood → zip → county), appraisal-style filters
(GLA ±350, year ±10, same asset class, no new construction, no condos-for-SFR),
haversine preference 1→1.5→2→3 mi (inventory-aware), then tag_classifier for
ARV / as-is / wholesale. Small neighborhoods/zips expand to neighbors earlier.

Primary path is DataSift only. Land comps are out of scope (separate skill).
Zillow is an optional unlock later — see references/zillow-unlock.md (dedupe into
market sales + rare assessor-lag investor buys; not a second comps engine).
Standalone posts a short summary to the record when commit_note=True.
Playbook: pass post_note=False so only the underwrite playbook writes the record.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PORTAL_URL = "https://developers.datasift.ai/"

# Appraisal-style defaults (residential sales comparison discipline).
GLA_TOLERANCE = 350
YEAR_TOLERANCE = 10
YEAR_TOLERANCE_RELAXED = 15
# Prefer closer sales; walk out only when the tighter ring is thin. Cap at 3 mi.
RADIUS_LADDER_MILES = (1.0, 1.5, 2.0, 3.0)
RADIUS_MAX_MILES = RADIUS_LADDER_MILES[-1]
# Price the closest ring that already has enough sales. Do not force a wider
# ring into the number just because more comps exist past it.
INCLUDE_RADIUS_MILES = 1.0
# Area inventory (sales + asks) matches "what's next to this property" on SiftMap.
AREA_RADIUS_MILES = 1.0
MIN_SALE_PRICE = 10_000
# A comp whose estimated value is this far from the subject is a different pocket
# (other side of the tracks, or a much nicer subdivision inside the same name).
AVM_BAND = 0.35
# The number and the top of the list come from the closest, most recent sales.
PRICE_POOL = 5
# A deed above this multiple of that house's own estimated value is not a comp.
SALE_VS_OWN_AVM = 2.0
MAX_SALE_PRICE_SFR = 1_500_000  # drop portfolio / bulk deed dollars on one parcel
MIN_REASONABLE_PPSF = 25
MAX_REASONABLE_PPSF = 400
COMP_LOOKBACK_DAYS = 274  # pricing legs must fall in the 9mo window
FLIP_BUY_LOOKBACK_DAYS = 540  # wholesale buy may be older if it feeds a recent flip
MIN_USABLE_COMPS = 3
TARGET_ZIP_COMPS = 9
TARGET_NBHD_COMPS = 5
TARGET_FLIPS = 3
MAX_DETAIL_OPENS = 70  # comps + area 6-mo + MLS
MAX_COUNTY_OPENS = 10  # don't burn the detail budget on far county noise
MAX_NEIGHBOR_NBHD = 3
MAX_ADJACENT_ZIPS = 3
MAX_LISTING_OPENS = 25  # map pins; list price comes from search (no detail required)
MAX_MLS_SOLD_OPENS = 15
MAX_AREA_TXN_OPENS = 120  # every arms-length sale inside the pricing radius gets a full record
MAP_PAGE_SIZE = 25  # SiftMap search page cap
# Inventory sizing (same asset class, no sale-date filter) drives early expand.
SMALL_NBHD_INVENTORY = 200   # ~100-home pockets rarely have 90d/6mo sold comps
SMALL_ZIP_INVENTORY = 3000   # tiny zips → pull adjacent zips inside the radius
# Personal-name buyers with this many properties count as investors.
PORTFOLIO_INVESTOR_MIN = 3
AREA_GLA_OUTLIER_PCT = 20  # flag subject if this far from area average GLA
# Appraisal / CMA practice: GLA line uses MARGINAL $/sqft, not average sale÷GLA.
# Starter band from AI / BPO training materials is ~30–50% of avg PPSF; we default 40%.
# Prefer sold comps within ±GLA_TOLERANCE — then no GLA haircut (matched size).
# Only when a bucket lacks same-size sales do we adjust smaller comps toward subject.
OVERAGE_PPSF_FACTOR = 0.40
MIN_SAME_SIZE_COMPS = 1  # enough same-size solds to skip the GLA haircut for that bucket
NEW_CONSTRUCTION_BUFFER_YEARS = 2

NON_DISCLOSURE_STATES = {
    "TX", "UT", "WY", "NM", "ID", "MT", "ND", "AK", "KS", "MS", "LA", "MO",
}

# Subject property_type → SiftMap boolean filter key(s). Condos never mix with SFR/TH/MH.
_TYPE_FILTERS: dict[str, dict[str, bool]] = {
    "single_family_residence": {"type_single_family": True},
    "single_family": {"type_single_family": True},
    "sfr": {"type_single_family": True},
    "townhouse": {"type_townhouse": True},
    "townhome": {"type_townhouse": True},
    "mobile_home": {"type_mobile_home": True},
    "manufactured": {"type_mobile_home": True},
    "condo": {"type_condo": True},
    "condominium": {"type_condo": True},
    "multi_family": {"type_multi_family": True},
    "land": {"type_land": True},
}


def _find_repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "clients" / "datasift_account.py").is_file():
            return parent
    raise SystemExit("Could not find clients/datasift_account.py")


_REPO = _find_repo_root()
_ENV = _REPO / ".env"
if _ENV.is_file():
    try:
        from dotenv import load_dotenv
        load_dotenv(_ENV, override=False)
    except ImportError:
        pass
_CLIENTS = str(_REPO / "clients")
if _CLIENTS not in sys.path:
    sys.path.insert(0, _CLIENTS)

import address_match  # noqa: E402
from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402
from tag_classifier import (  # noqa: E402
    classify_record_for_comping,
    is_corporation,
    is_institutional,
)


def _pick_map_id(find: dict) -> Any:
    rows = find.get("properties") or []
    if not rows:
        return None
    return rows[0].get("id")


def _median(vals: list[float]) -> float | None:
    clean = sorted(v for v in vals if v is not None)
    if not clean:
        return None
    mid = len(clean) // 2
    if len(clean) % 2:
        return clean[mid]
    return round((clean[mid - 1] + clean[mid]) / 2, 2)


def _mean(vals: list[float]) -> float | None:
    clean = [float(v) for v in vals if v is not None]
    if not clean:
        return None
    return round(sum(clean) / len(clean), 0)


def _gla_in_range(comp_gla: Any, subject_gla: float | None, tol: int = GLA_TOLERANCE) -> bool:
    if subject_gla is None or comp_gla is None:
        return False
    try:
        return abs(float(comp_gla) - float(subject_gla)) <= tol
    except (TypeError, ValueError):
        return False


def _derive_marginal_gla_rate(rows: list[dict], *, price_key: str = "sale_price") -> float | None:
    """OLS slope of price ~ GLA from area sales (marginal $/sqft). Needs ≥8 points."""
    pts: list[tuple[float, float]] = []
    for r in rows:
        try:
            g = float(r.get("gla") or 0)
            p = float(r.get(price_key) or 0)
        except (TypeError, ValueError):
            continue
        if g < 200 or p < MIN_SALE_PRICE or p > MAX_SALE_PRICE_SFR:
            continue
        pts.append((g, p))
    if len(pts) < 8:
        return None
    n = float(len(pts))
    sx = sum(g for g, _ in pts)
    sy = sum(p for _, p in pts)
    sxx = sum(g * g for g, _ in pts)
    sxy = sum(g * p for g, p in pts)
    den = n * sxx - sx * sx
    if abs(den) < 1e-6:
        return None
    slope = (n * sxy - sx * sy) / den
    if slope <= 5 or slope > MAX_REASONABLE_PPSF:
        return None
    return round(slope, 2)


def _bucket_anchors(
    rows: list[dict],
    *,
    subject_gla: float | None,
    area_avg_gla: float | None,
    price_key: str = "sale_price",
    local_gla_rate: float | None = None,
) -> dict[str, Any]:
    """
    Appraisal/CMA-style pricing for one bucket.

    1. Prefer solds within ±GLA_TOLERANCE → median $/sqft × subject GLA (no haircut).
    2. Else adjust each smaller/larger comp toward subject at marginal GLA rate
       (~40% of avg PPSF starter, or local regression when available).
    """
    out: dict[str, Any] = {
        "anchor_raw": None,
        "anchor_value": None,
        "anchor_on_area_avg_gla": None,
        "overage_sqft": None,
        "overage_factor": OVERAGE_PPSF_FACTOR,
        "marginal_gla_rate": None,
        "marginal_gla_rate_source": None,
        "adjusted": False,
        "pricing_basis": "none",
        "median_ppsf": None,
        "in_gla_range_count": 0,
    }
    if not subject_gla:
        return out

    in_range = [
        r for r in rows
        if r.get("gla_in_range") and (r.get("ppsf") or (r.get(price_key) and r.get("gla")))
    ]
    out["in_gla_range_count"] = len(in_range)

    def _row_ppsf(r: dict) -> float | None:
        if r.get("ppsf"):
            try:
                return float(r["ppsf"])
            except (TypeError, ValueError):
                pass
        try:
            return round(float(r[price_key]) / float(r["gla"]), 2)
        except (TypeError, ValueError, KeyError, ZeroDivisionError):
            return None

    # --- Same-size comps: rule does not apply ---
    if len(in_range) >= MIN_SAME_SIZE_COMPS:
        in_range = _by_priority(in_range)[:PRICE_POOL]
        ppsfs = [p for r in in_range if (p := _row_ppsf(r)) is not None]
        med = _median(ppsfs)
        out["median_ppsf"] = med
        out["pricing_basis"] = "same_size_comps"
        if med:
            raw = round(med * float(subject_gla), 0)
            out["anchor_raw"] = raw
            out["anchor_value"] = raw
            if area_avg_gla and area_avg_gla > 200:
                out["anchor_on_area_avg_gla"] = round(med * float(area_avg_gla), 0)
        return out

    # --- No same-size set: adjust comps toward subject (sales comparison grid) ---
    usable = []
    for r in rows:
        try:
            price = float(r[price_key])
            gla = float(r["gla"])
        except (TypeError, ValueError, KeyError):
            continue
        if price < MIN_SALE_PRICE or gla < 200:
            continue
        usable.append((price, gla, _row_ppsf(r)))
    if not usable:
        return out

    ppsfs = [p for _, _, p in usable if p is not None]
    med = _median(ppsfs)
    out["median_ppsf"] = med
    if med:
        out["anchor_raw"] = round(med * float(subject_gla), 0)
        if area_avg_gla and area_avg_gla > 200:
            out["anchor_on_area_avg_gla"] = round(med * float(area_avg_gla), 0)

    rate = local_gla_rate
    rate_src = "local_regression" if rate else None
    if not rate and med:
        rate = round(float(med) * OVERAGE_PPSF_FACTOR, 2)
        rate_src = f"starter_{int(OVERAGE_PPSF_FACTOR * 100)}pct_of_ppsf"
    if not rate:
        return out

    adjusted_prices = [
        price + (float(subject_gla) - gla) * rate
        for price, gla, _ in usable
    ]
    adjusted_prices = [p for p in adjusted_prices if p > MIN_SALE_PRICE]
    if not adjusted_prices:
        return out

    out["anchor_value"] = round(float(_median(adjusted_prices) or adjusted_prices[0]), 0)
    out["marginal_gla_rate"] = rate
    out["marginal_gla_rate_source"] = rate_src
    out["adjusted"] = True
    out["pricing_basis"] = "gla_adjusted_comps"
    out["overage_sqft"] = round(
        float(subject_gla) - (sum(g for _, g, _ in usable) / len(usable)),
        0,
    )
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _cut_date(days: int) -> str:
    return (_now() - timedelta(days=days)).strftime("%Y-%m-%d")


def _parse_zip(raw: Any) -> str | None:
    """Prefer a trailing ZIP (…, ST 32218) so street numbers like 10562 aren't mistaken."""
    if raw is None:
        return None
    text = str(raw).strip()
    m = re.search(r"\b([A-Z]{2})\s+(\d{5})(?:-\d{4})?\s*$", text, re.IGNORECASE)
    if m:
        return m.group(2)
    m = re.search(r"\b(\d{5})(?:-\d{4})?\s*$", text)
    if m:
        return m.group(1)
    # Bare ZIP / postal_code fields
    if re.fullmatch(r"\d{5}(?:-\d{4})?", text):
        return text[:5]
    return None


def _parcel_centroid(wkt: str | None) -> tuple[float, float] | None:
    """Return (lat, lon) centroid from a WKT POLYGON string."""
    if not wkt or not isinstance(wkt, str):
        return None
    m = re.search(r"POLYGON\s*\(\((.+?)\)\)", wkt, re.IGNORECASE | re.DOTALL)
    if not m:
        return None
    pts: list[tuple[float, float]] = []
    for part in m.group(1).split(","):
        bits = part.strip().split()
        if len(bits) >= 2:
            try:
                lon, lat = float(bits[0]), float(bits[1])
            except ValueError:
                continue
            pts.append((lat, lon))
    if not pts:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def _type_filters(property_type: str | None, property_use: str | None) -> dict[str, bool]:
    raw = (property_type or property_use or "single_family_residence").strip().lower().replace(" ", "_")
    if "land" in raw or raw in {"vacant_land", "lot"}:
        return {"type_land": True}
    if "condo" in raw:
        return {"type_condo": True}
    if "town" in raw:
        return {"type_townhouse": True}
    if "mobile" in raw or "manufactured" in raw:
        return {"type_mobile_home": True}
    if "multi" in raw:
        return {"type_multi_family": True}
    return _TYPE_FILTERS.get(raw, {"type_single_family": True})


def _is_land(filters: dict[str, bool]) -> bool:
    return bool(filters.get("type_land"))


def _parse_sale_date(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw)[:10]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _within_days(raw: Any, max_days: int) -> bool:
    dt = _parse_sale_date(raw)
    if not dt:
        return False
    return (_now() - dt).days <= max_days


def _ppsf_sane(ppsf: Any, price: Any = None) -> bool:
    try:
        p = float(ppsf)
    except (TypeError, ValueError):
        return False
    if p < MIN_REASONABLE_PPSF or p > MAX_REASONABLE_PPSF:
        return False
    if price is not None:
        try:
            if float(price) > MAX_SALE_PRICE_SFR:
                return False
        except (TypeError, ValueError):
            return False
    return True


def _same_neighborhood(comp_nbhd: Any, subject_nbhd: Any) -> bool:
    """True when both names match. Search rows sometimes append ', ST'."""
    if isinstance(comp_nbhd, dict):
        comp_nbhd = comp_nbhd.get("name")
    if isinstance(subject_nbhd, dict):
        subject_nbhd = subject_nbhd.get("name")
    comp = str(comp_nbhd or "").strip().casefold()
    subj = str(subject_nbhd or "").strip().casefold()
    if not comp or not subj:
        return False
    return comp == subj or comp.startswith(subj + ",")


def _same_value_pocket(comp_avm: Any, subject_avm: Any) -> bool:
    """False when the comp's estimated value is a different market than the subject."""
    try:
        comp = float(comp_avm)
        subj = float(subject_avm)
    except (TypeError, ValueError):
        return True
    if comp <= 0 or subj <= 0:
        return True
    ratio = comp / subj
    return (1 - AVM_BAND) <= ratio <= (1 + AVM_BAND)


def _sale_age_days(raw: Any) -> int:
    dt = _parse_sale_date(raw)
    if not dt:
        return 9999
    return max(0, (_now() - dt).days)


def _priority(row: dict) -> tuple:
    """Closer wins. Inside the same quarter-mile, the newer sale wins."""
    dist = row.get("distance_miles")
    try:
        dist_f = float(dist) if dist is not None else 99.0
    except (TypeError, ValueError):
        dist_f = 99.0
    band = round(dist_f * 4) / 4
    return (band, _sale_age_days(row.get("sale_date")), dist_f)


def _price_fits_house(price: Any, comp_avm: Any) -> bool:
    """False when the deed is far above what that house itself is estimated at."""
    try:
        p = float(price)
        avm = float(comp_avm)
    except (TypeError, ValueError):
        return True
    if p <= 0 or avm <= 0:
        return True
    return p <= avm * SALE_VS_OWN_AVM


def _by_priority(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=_priority)


def _leg_ok(leg: dict) -> bool:
    """Drop institutional / interfamily / toy-dollar / portfolio legs from pricing math."""
    tags = set(leg.get("tags") or [])
    if tags & {"INSTITUTIONAL_BUYER", "INTERFAMILY"}:
        return False
    price = leg.get("sale_price")
    try:
        if price is None or float(price) < MIN_SALE_PRICE:
            return False
        if float(price) > MAX_SALE_PRICE_SFR:
            return False
    except (TypeError, ValueError):
        return False
    buyer = (leg.get("buyer_name") or "").upper()
    if any(k in buyer for k in ("PROGRESS RESIDENTIAL", "INVITATION HOMES", "FANNIE", "FREDDIE")):
        return False
    return True


def _candidate_ok(c: dict, *, max_age_days: int | None = COMP_LOOKBACK_DAYS) -> bool:
    if not c.get("ppsf"):
        return False
    if not _ppsf_sane(c.get("ppsf"), c.get("sale_price")):
        return False
    try:
        if float(c.get("sale_price") or 0) < MIN_SALE_PRICE:
            return False
    except (TypeError, ValueError):
        return False
    buyer = (c.get("buyer_name") or "").upper()
    if any(k in buyer for k in ("PROGRESS RESIDENTIAL", "INVITATION HOMES", "FANNIE", "FREDDIE", "CITY OF")):
        return False
    if max_age_days is not None and not _within_days(c.get("sale_date"), max_age_days):
        return False
    return True


def _money(v: Any) -> str:
    try:
        if v is None:
            return "—"
        return f"${int(round(float(v))):,}"
    except (TypeError, ValueError):
        return "—"


def _ppsf(v: Any) -> str:
    try:
        if v is None:
            return "—"
        return f"${float(v):,.0f}/sqft"
    except (TypeError, ValueError):
        return "—"


def _owner_looks_investor(owner_info: dict | None, *, absentee: bool = False) -> bool:
    """Personal-name buyers can still be investors — portfolio size is the tell."""
    oi = owner_info or {}
    try:
        total = int(oi.get("total_properties") or 0)
    except (TypeError, ValueError):
        total = 0
    if total >= PORTFOLIO_INVESTOR_MIN:
        return True
    if absentee and total >= 2:
        return True
    return False


def _dom_from_detail(d: dict) -> int | None:
    mh = d.get("mls_history") or []
    for m in mh:
        if m.get("status") == "Sold" and m.get("days_listed") is not None:
            try:
                return int(m["days_listed"])
            except (TypeError, ValueError):
                pass
    raw = d.get("mls_days_on_market")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _active_listing(d: dict) -> dict | None:
    mh = d.get("mls_history") or []
    live = None
    for m in mh:
        if m.get("status") in {"Active", "Pending", "Contingent"}:
            live = m
            break
    if not live:
        return None
    price = live.get("price") or d.get("mls_listing_price")
    if not price:
        return None
    try:
        dom_i = int(live["days_listed"]) if live.get("days_listed") is not None else None
    except (TypeError, ValueError):
        dom_i = None
    return {
        "list_price": float(price),
        "status": live.get("status") or "Active",
        "days_listed": dom_i,
        "ppsf": live.get("sqft_price"),
    }


def _human_stopped_at(raw: str | None) -> str:
    """county_183d → 'county search, last 6 months'."""
    if not raw:
        return "full search"
    text = str(raw)
    geo = "nearby area"
    if text.startswith("neighbor_nbhd"):
        geo = "neighboring neighborhoods"
    elif text.startswith("adjacent_zip"):
        geo = "nearby zip codes"
    elif "neighborhood" in text:
        geo = "the neighborhood"
    elif "zip" in text:
        geo = "the zip code"
    elif "county" in text:
        geo = "the county"
    window = "recent sales"
    if "90d" in text:
        window = "last 90 days"
    elif "183d" in text or "_183" in text:
        window = "last 6 months"
    elif "274d" in text:
        window = "last 9 months"
    if "year15" in text:
        window += " (wider year-built range)"
    return f"{geo}, {window}"


def _note_text(address: str, summary: dict) -> str:
    """Lean board post: size caveat first, subject + area-avg sized values, starred comps."""
    subj = summary.get("subject") or {}
    search = summary.get("search") or {}
    arv = summary.get("arv") or {}
    market = summary.get("market") or {}
    as_is = summary.get("as_is") or {}
    wh = summary.get("wholesale") or {}
    area = summary.get("area_context") or {}
    listings = summary.get("listings") or {}
    dom = summary.get("dom") or {}
    size = summary.get("size_adjustment") or {}
    gla = subj.get("gla")
    try:
        gla_i = int(round(float(gla))) if gla is not None else None
    except (TypeError, ValueError):
        gla_i = None
    gla_s = f"{gla_i:,} sqft" if gla_i else "sqft n/a"
    area_gla = area.get("avg_gla")
    try:
        area_gla_i = int(round(float(area_gla))) if area_gla else None
    except (TypeError, ValueError):
        area_gla_i = None
    radius = search.get("radius_miles")
    thin = summary.get("thin_market")
    wh_source = wh.get("source") or "none"
    outlier = bool(area.get("gla_outlier") or size.get("gla_outlier"))
    in_range_n = size.get("comps_in_gla_range") or 0

    lines = [
        f"COMPS — {subj.get('formatted') or address}",
        f"{gla_s} · built {subj.get('year_built') or '?'} · "
        f"{subj.get('neighborhood') or 'n/a'} · {subj.get('zip') or '?'}",
    ]
    if area_gla_i and gla_i:
        vs = area.get("subject_vs_avg_gla_pct")
        vs_s = f"{vs:+.0f}%" if vs is not None else ""
        lines += ["", f"SIZE: subject {gla_i:,} sqft · area avg {area_gla_i:,} sqft"
                  + (f" ({vs_s} vs avg)" if vs_s else "")
                  + f" · {in_range_n} sold within ±{GLA_TOLERANCE} sqft."]
        if outlier:
            lines.append(
                "  Verify assessor / addition — subject is a size outlier for this pocket."
            )
        if size.get("buckets_gla_adjusted"):
            rate = size.get("marginal_gla_rate")
            src = size.get("marginal_gla_rate_source") or ""
            rate_s = f"${rate:.0f}/sqft" if rate else f"{int(OVERAGE_PPSF_FACTOR * 100)}% of $/sqft"
            lines.append(
                f"  Buckets without same-size sales: comps adjusted toward subject at "
                f"{rate_s} marginal GLA (appraisal/CMA — not full sale÷sqft)"
                + (f" [{src}]" if src else "")
                + "."
            )
        else:
            lines.append(
                f"  Same-size comps (±{GLA_TOLERANCE}) available — no GLA haircut on those buckets."
            )

    def _val_line(label: str, bucket: dict, suffix: str) -> str:
        primary = _money(bucket.get("anchor_value"))
        raw = bucket.get("anchor_raw")
        bit = f"  {label:<11} {primary}   {suffix}"
        if (
            bucket.get("adjusted")
            and raw
            and bucket.get("anchor_value")
            and abs(float(raw) - float(bucket["anchor_value"])) >= 1000
        ):
            bit += f"  (full-sqft raw {_money(raw)})"
        return bit

    lines += [
        "",
        "THIS PROPERTY (sold comps first; GLA-adjust only if no ±"
        f"{GLA_TOLERANCE} match)",
        _val_line(
            "ARV:",
            arv,
            f"({arv.get('count') or 0} flip resales"
            f"{', same-size' if arv.get('pricing_basis') == 'same_size_comps' else ', GLA-adj' if arv.get('adjusted') else ''})",
        ),
        _val_line(
            "Market:",
            market,
            f"({market.get('count') or 0} homeowner sales"
            f"{', same-size' if market.get('pricing_basis') == 'same_size_comps' else ', GLA-adj' if market.get('adjusted') else ''})",
        ),
        _val_line(
            "As-is:",
            as_is,
            f"({as_is.get('count') or 0} investor/rental buys"
            f"{', same-size' if as_is.get('pricing_basis') == 'same_size_comps' else ', GLA-adj' if as_is.get('adjusted') else ''})",
        ),
        _val_line(
            "Wholesale:",
            wh,
            "(flipper buys)" if wh_source == "real_comps"
            else "(ARV × 55%)" if wh_source == "formula_fallback"
            else "(insufficient data)",
        ),
    ]
    if listings.get("anchor_value") or listings.get("median_list_on_subject") or listings.get("search_total"):
        n_list = listings.get("search_total") or listings.get("count") or 0
        list_anchor = listings.get("anchor_value") or listings.get("median_list_on_subject")
        list_raw = listings.get("anchor_raw")
        bit = (
            f"  {'Listed ask:':<11} {_money(list_anchor)}   "
            f"({n_list} active/pending within "
            f"{(listings.get('radius_miles') or AREA_RADIUS_MILES):g} mi)"
        )
        if (
            listings.get("adjusted")
            and list_raw
            and list_anchor
            and abs(float(list_raw) - float(list_anchor)) >= 1000
        ):
            bit += f"  (full-sqft raw {_money(list_raw)})"
        lines.append(bit)

    if area_gla_i:
        lines += [
            "",
            f"IF AREA-AVG SIZE (~{area_gla_i:,} sqft) — same $/sqft, no overage",
            f"  {'ARV:':<11} {_money(arv.get('anchor_on_area_avg_gla'))}",
            f"  {'Market:':<11} {_money(market.get('anchor_on_area_avg_gla'))}",
            f"  {'As-is:':<11} {_money(as_is.get('anchor_on_area_avg_gla'))}",
            f"  {'Wholesale:':<11} {_money(wh.get('anchor_on_area_avg_gla'))}",
        ]
        if listings.get("anchor_on_area_avg_gla"):
            lines.append(
                f"  {'Listed ask:':<11} {_money(listings.get('anchor_on_area_avg_gla'))}"
            )

    tx = area.get("transactions_6mo") or {}
    if tx.get("count") or dom.get("avg_days_on_market") is not None:
        lines.append("")
        lines.append("AREA CONTEXT")
    if tx.get("count"):
        rmi = tx.get("radius_miles") or area.get("radius_miles") or AREA_RADIUS_MILES
        look = tx.get("lookback_days") or COMP_LOOKBACK_DAYS
        bit = f"  {rmi:g}mi sales: avg {_money(tx.get('avg_sale_price'))}"
        if tx.get("avg_gla"):
            bit += f" · avg {int(tx['avg_gla']):,} sqft"
        priced = tx.get("priced_sample_n")
        if priced and priced < tx.get("count"):
            bit += f"   ({tx.get('count')} arms-length / last {look}d · avgs from {priced})"
        else:
            bit += f"   ({tx.get('count')} arms-length / last {look}d)"
        lines.append(bit)
    if dom.get("avg_days_on_market") is not None:
        lines.append(
            f"  Avg DOM:    {int(dom.get('avg_days_on_market'))} days   "
            f"({dom.get('count') or 0} sold with list history)"
        )

    lines += [
        "",
        "Numbers above are from the comps below. "
        "Not adjusted for condition. Wholesale = flipper buy; ARV = their resale. "
        "List prices are asks — they can cut.",
        f"+ = same neighborhood. * = within ±{GLA_TOLERANCE} sqft of this house.",
        f"Based on {summary.get('usable_count') or 0} sold comps within {radius} mi "
        f"({_human_stopped_at(search.get('stopped_at'))})"
        + (" — thin set, verify manually." if thin else "."),
    ]
    for caveat in summary.get("caveats") or []:
        if str(caveat).startswith("Left out"):
            lines.append(caveat)

    def _list(
        rows: list,
        title: str,
        *,
        price_key: str = "sale_price",
        avg_price: Any = None,
        n: int = 6,
    ) -> None:
        if not rows:
            return
        lines.append("")
        head = title
        if avg_price:
            label = "avg ask" if price_key == "list_price" else "avg sale"
            head += f" — {label} {_money(avg_price)}"
        head += f" ({min(len(rows), n)} shown)"
        lines.append(head)
        for r in rows[:n]:
            marks = ""
            if r.get("in_neighborhood"):
                marks += "+"
            if r.get("gla_in_range"):
                marks += "*"
            star = f"{marks:<2}"
            addr = r.get("address") or "?"
            dist = r.get("distance_miles")
            dist_s = f", {dist:.1f} mi" if isinstance(dist, (int, float)) else ""
            extra = ""
            try:
                cg = float(r["gla"]) if r.get("gla") else None
            except (TypeError, ValueError):
                cg = None
            if cg:
                extra += f", {int(cg):,} sqft"
            if r.get("dom") is not None:
                extra += f", {r['dom']} DOM"
            if r.get("days_listed") is not None:
                extra += f", {r['days_listed']} days listed"
            if r.get("status") and price_key == "list_price":
                extra = f", {r['status']}" + extra
            when = r.get("sale_date") or ""
            bits = [b for b in (when, dist_s[2:] if dist_s else "", extra[2:] if extra else "") if b]
            lines.append(
                f"  {star}· {addr} — {_money(r.get(price_key))} ({', '.join(bits)})"
            )

    _list(
        arv.get("candidates") or [],
        "ARV comps",
        avg_price=arv.get("avg_sale_price"),
    )
    _list(
        market.get("candidates") or [],
        "Market comps (homeowner / retail)",
        avg_price=market.get("avg_sale_price"),
    )
    _list(
        as_is.get("candidates") or [],
        "As-is comps (investor / rental buys)",
        avg_price=as_is.get("avg_sale_price"),
    )
    _list(
        wh.get("candidates") or [],
        "Wholesale comps (flipper purchase prices)",
        avg_price=wh.get("avg_sale_price"),
    )
    _list(
        (area.get("transactions_6mo") or {}).get("candidates") or [],
        f"Area {AREA_RADIUS_MILES:g}mi arms-length sales (end-buyers)",
        avg_price=tx.get("avg_sale_price"),
    )
    _list(
        listings.get("candidates") or [],
        "Currently listed / pending (asking)",
        price_key="list_price",
        avg_price=listings.get("avg_list_price"),
    )

    return "\n".join(lines)


def _base_filters(
    *,
    gla: float,
    year_built: int | None,
    type_flags: dict[str, bool],
    sold_after: str,
    year_tol: int = YEAR_TOLERANCE,
) -> dict[str, Any]:
    year_now = _now().year
    filters: dict[str, Any] = {
        **type_flags,
        "extra_building_sqft_min": max(1, int(gla - GLA_TOLERANCE)),
        "extra_building_sqft_max": int(gla + GLA_TOLERANCE),
        "extra_last_sale_date_min": sold_after,
        "extra_last_sale_value_min": 1000,
        "extra_is_last_sale_interfamily": False,
    }
    if year_built:
        filters["extra_year_built_min"] = int(year_built) - year_tol
        # Cap so brand-new construction never enters the set.
        filters["extra_year_built_max"] = min(
            int(year_built) + year_tol,
            year_now - NEW_CONSTRUCTION_BUFFER_YEARS,
        )
    else:
        filters["extra_year_built_max"] = year_now - NEW_CONSTRUCTION_BUFFER_YEARS
    return filters


def _radius_polygon(lat: float, lon: float, miles: float) -> list[dict[str, float]]:
    """Axis-aligned box around a point — same idea as a tight SiftMap viewport."""
    dlat = miles / 69.0
    dlon = miles / (69.0 * math.cos(math.radians(lat)))
    return [
        {"lat": lat - dlat, "lon": lon - dlon},
        {"lat": lat - dlat, "lon": lon + dlon},
        {"lat": lat + dlat, "lon": lon + dlon},
        {"lat": lat + dlat, "lon": lon - dlon},
        {"lat": lat - dlat, "lon": lon - dlon},
    ]


def _map_search_pages(
    account: Account,
    query: dict[str, Any],
    *,
    max_rows: int = 200,
) -> tuple[int | None, list[dict]]:
    """Page SiftMap search (25/page) until max_rows or total exhausted."""
    rows: list[dict] = []
    total: int | None = None
    offset = 0
    while len(rows) < max_rows:
        try:
            got = account.map_search(query, limit=MAP_PAGE_SIZE, offset=offset)
        except CRMError:
            break
        if total is None:
            try:
                total = int(got.get("total")) if got.get("total") is not None else None
            except (TypeError, ValueError):
                total = None
        batch = got.get("properties") or []
        if not batch:
            break
        rows.extend(batch)
        offset += len(batch)
        if total is not None and offset >= total:
            break
        if len(batch) < MAP_PAGE_SIZE:
            break
    return total, rows[:max_rows]


def _geo_query(
    *,
    mode: str,
    neighborhood: str | None,
    state: str | None,
    zip_code: str | None,
    county: str | None,
    filters: dict[str, Any],
    extra_zips: list[str] | None = None,
) -> dict[str, Any]:
    f = dict(filters)
    if mode == "neighborhood" and neighborhood:
        label = f"{neighborhood}, {state}" if state else neighborhood
        f["neighborhoods"] = json.dumps([label])
        f["neighborhoods_mode"] = "include"
        addresses = [{"type": "zip", "search": zip_code}] if zip_code else (
            [{"type": "county", "search": county, "state": state}] if county and state else []
        )
    elif mode == "zip" and zip_code:
        zips = [zip_code] + [z for z in (extra_zips or []) if z and z != zip_code]
        if state:
            f["zip_codes"] = json.dumps([f"{z}, {state}" for z in zips])
            f["zip_codes_mode"] = "include"
        # Search the primary zip address; zip_codes filter includes extras.
        addresses = [{"type": "zip", "search": zip_code}]
    elif mode == "county" and county and state:
        addresses = [{"type": "county", "search": county, "state": state}]
    else:
        addresses = [{"type": "zip", "search": zip_code}] if zip_code else []
    return {"addresses": addresses, "filters": f}


def _size_inventory(
    account: Account,
    *,
    mode: str,
    neighborhood: str | None,
    state: str | None,
    zip_code: str | None,
    county: str | None,
    type_flags: dict[str, bool],
) -> int | None:
    """Total properties in geo for the same asset class (no sale-date filter)."""
    filters = dict(type_flags)
    query = _geo_query(
        mode=mode,
        neighborhood=neighborhood,
        state=state,
        zip_code=zip_code,
        county=county,
        filters=filters,
    )
    if not query.get("addresses"):
        return None
    try:
        got = account.map_search(query, limit=1)
        total = got.get("total")
        return int(total) if total is not None else None
    except (CRMError, TypeError, ValueError):
        return None


def _build_waterfall(
    *,
    small_nbhd: bool,
    small_zip: bool,
) -> list[tuple[str, int]]:
    """Narrow-first date/geo rungs. Tiny inventory skips hopeless narrow rungs."""
    if small_nbhd:
        # One nbhd probe then jump to zip — a 100-home pocket rarely has 3 recent sales.
        nbhd = [("neighborhood", 183)]
    else:
        nbhd = [("neighborhood", 90), ("neighborhood", 183), ("neighborhood", 274)]
    if small_zip:
        # Short zip walk, then county sooner so adjacent pockets can enter.
        zip_rungs = [("zip", 90), ("zip", 183)]
        county = [("county", 90), ("county", 183)]
    else:
        zip_rungs = [("zip", 90), ("zip", 183), ("zip", 274)]
        county = [("county", 183)]
    return nbhd + zip_rungs + county


def _enough(
    *,
    mode: str,
    flips_in_nbhd: int,
    usable_in_nbhd: int,
    usable_in_radius: int,
) -> bool:
    if mode == "neighborhood":
        if flips_in_nbhd >= TARGET_FLIPS:
            return True
        if usable_in_nbhd >= TARGET_NBHD_COMPS:
            return True
    if usable_in_radius >= TARGET_ZIP_COMPS:
        return True
    return False


def _usable_within(dossiers: dict[str, dict], radius: float) -> int:
    """Count recent arms-length sales in-radius — not historical flip flags."""
    n = 0
    for doc in dossiers.values():
        dist = doc.get("distance_miles")
        if dist is not None and dist > radius and not doc.get("in_neighborhood"):
            continue
        price = doc.get("last_sale_price")
        date = doc.get("last_sale_date")
        if not price or not _within_days(date, COMP_LOOKBACK_DAYS):
            continue
        try:
            pval = float(price)
        except (TypeError, ValueError):
            continue
        if pval < MIN_SALE_PRICE or pval > MAX_SALE_PRICE_SFR:
            continue
        n += 1
    return n


def _pick_radius(dossiers: dict[str, dict]) -> float:
    """Smallest ring on the ladder that clears MIN_USABLE_COMPS; else max 3 mi."""
    for r in RADIUS_LADDER_MILES:
        if _usable_within(dossiers, r) >= MIN_USABLE_COMPS:
            return r
    return RADIUS_MAX_MILES


def run_comps(
    address: str,
    *,
    post_note: bool = True,
    commit_map: bool = False,
    commit_note: bool = False,
) -> dict:
    """Pull subject + neighbor comps; classify into ARV / as-is / wholesale."""
    account = Account()
    caveats: list[str] = []
    found = address_match.resolve(address, account.find_record(address) or [])
    crm = found["record"] if found["status"] == "match" else None
    crm_uuid = (crm or {}).get("uuid")
    if found["status"] == "ambiguous":
        caveats.append(f"CRM record not used: {found['reason']}")

    prop_id = None
    subj_lat = subj_lon = None
    zip_code = None
    state = None
    county = None
    full: dict = {}

    if crm_uuid:
        try:
            full = account.record(crm_uuid)
            if address_match.compare_record(address, full) == "conflict":
                caveats.append("The CRM record found is a different property. Not using it.")
                crm_uuid, full = None, {}
            prop_id = full.get("dataflik_id") or full.get("dataflikId")
            addr_obj = full.get("address") if isinstance(full.get("address"), dict) else {}
            subj_lat = addr_obj.get("latitude")
            subj_lon = addr_obj.get("longitude")
            zip_code = _parse_zip(addr_obj.get("postal_code") or addr_obj.get("zip"))
            state = (addr_obj.get("state") or "").upper() or None
            county = addr_obj.get("county")
        except CRMError as e:
            caveats.append(f"CRM full record skipped: {e}")

    find = account.map_find(address)
    subject_avm = None
    if find and find.get("properties"):
        hit = find["properties"][0]
        subject_avm = hit.get("estimatedValue") or hit.get("estimated_value")
        if not prop_id:
            prop_id = _pick_map_id(find)
            zip_code = zip_code or _parse_zip(hit.get("address"))
            county = county or hit.get("county")

    if not prop_id:
        return {
            "ok": False,
            "exit_code": 3,
            "error": "no_siftmap_match",
            "address": address,
            "crm_uuid": crm_uuid,
            "map_find": find,
            "fix": "No SiftMap hit for that address.",
        }

    # Subject detail is free when the CRM already owns the row; neighbors cost usage.
    open_map = commit_map or bool(crm_uuid and prop_id)
    detail_wrap = account.map_detail(prop_id, commit=open_map)
    if not open_map:
        return {
            "ok": False,
            "exit_code": 4,
            "error": "map_detail_needs_commit",
            "address": address,
            "crm_uuid": crm_uuid,
            "property_id": prop_id,
            "preview": detail_wrap,
            "fix": "Opening SiftMap detail costs property usage. Re-run with commit_map=True after the operator confirms.",
        }

    detail = detail_wrap.get("detail") if isinstance(detail_wrap, dict) else None
    if not isinstance(detail, dict):
        return {
            "ok": False,
            "exit_code": 1,
            "error": "map_detail_empty",
            "address": address,
            "property_id": prop_id,
            "raw": detail_wrap,
        }

    # Fallback subject coords from parcel boundary when CRM has none.
    if subj_lat is None or subj_lon is None:
        c = _parcel_centroid(detail.get("parcel_boundary"))
        if c:
            subj_lat, subj_lon = c
    state = state or (detail.get("state") or "").upper() or None
    county = county or detail.get("county") or detail.get("county_name")
    zip_code = zip_code or _parse_zip(detail.get("zip") or detail.get("zip_code") or address)
    nbhd_obj = detail.get("neighborhood")
    neighborhood = nbhd_obj.get("name") if isinstance(nbhd_obj, dict) else nbhd_obj
    gla = detail.get("living_square_feet") or detail.get("size") or detail.get("building_square_feet")
    year_built = detail.get("years_built") or detail.get("year_built")
    property_type = detail.get("property_type") or detail.get("type")
    type_flags = _type_filters(property_type, detail.get("property_use"))

    if _is_land(type_flags):
        return {
            "ok": False,
            "exit_code": 5,
            "error": "land_comps_out_of_scope",
            "address": address,
            "property_id": prop_id,
            "crm_uuid": crm_uuid,
            "fix": "Subject looks like vacant land. Residential comps skill skips land — use a land/APN comps skill later.",
            "subject": {"property_type": property_type, "apn": detail.get("apn")},
        }

    if not gla:
        return {
            "ok": False,
            "exit_code": 1,
            "error": "missing_gla",
            "address": address,
            "property_id": prop_id,
            "fix": "Subject has no living_square_feet — cannot build PPSF filters.",
        }

    try:
        gla_f = float(gla)
    except (TypeError, ValueError):
        return {
            "ok": False,
            "exit_code": 1,
            "error": "bad_gla",
            "address": address,
            "detail": str(gla),
        }

    if year_built is not None:
        try:
            year_built = int(year_built)
        except (TypeError, ValueError):
            year_built = None

    disclosure = "non_disclosure" if state in NON_DISCLOSURE_STATES else "disclosure"
    if disclosure == "non_disclosure":
        caveats.append(
            f"{state} is non-disclosure — sold prices may be incomplete; treat PPSF with wider bands."
        )

    # Inventory sizing — drives whether we expect comps in-nbhd / in-zip.
    nbhd_inventory = _size_inventory(
        account,
        mode="neighborhood",
        neighborhood=neighborhood,
        state=state,
        zip_code=zip_code,
        county=county,
        type_flags=type_flags,
    ) if neighborhood else None
    zip_inventory = _size_inventory(
        account,
        mode="zip",
        neighborhood=None,
        state=state,
        zip_code=zip_code,
        county=county,
        type_flags=type_flags,
    ) if zip_code else None
    small_nbhd = nbhd_inventory is not None and nbhd_inventory < SMALL_NBHD_INVENTORY
    small_zip = zip_inventory is not None and zip_inventory < SMALL_ZIP_INVENTORY
    inventory = {
        "neighborhood_total": nbhd_inventory,
        "zip_total": zip_inventory,
        "small_neighborhood": small_nbhd,
        "small_zip": small_zip,
        "thresholds": {
            "small_neighborhood_below": SMALL_NBHD_INVENTORY,
            "small_zip_below": SMALL_ZIP_INVENTORY,
        },
    }
    if small_nbhd:
        caveats.append(
            f"Neighborhood inventory only {nbhd_inventory} same-class properties "
            f"(<{SMALL_NBHD_INVENTORY}) — unlikely to hold enough recent sales; "
            "expanding to neighboring pockets / zip sooner."
        )
    if small_zip:
        caveats.append(
            f"Zip inventory only {zip_inventory} same-class properties "
            f"(<{SMALL_ZIP_INVENTORY}) — will pull adjacent zips inside "
            f"{RADIUS_MAX_MILES} mi when needed."
        )

    subject_classified = classify_record_for_comping(detail)
    subject = {
        "address": address if not detail.get("address") else (
            # detail often omits formatted address; prefer CRM / input
            full.get("address", {}).get("street", address) if isinstance(full.get("address"), dict) else address
        ),
        "formatted": (
            f"{full['address'].get('street')}, {full['address'].get('city')}, "
            f"{full['address'].get('state')} {full['address'].get('postal_code')}"
            if isinstance(full.get("address"), dict) else address
        ),
        "gla": gla_f,
        "beds": detail.get("bedrooms"),
        "baths": detail.get("bathrooms"),
        "year_built": year_built,
        "neighborhood": neighborhood,
        "estimated_value": subject_avm,
        "subdivision": detail.get("subdivision"),
        "zip": zip_code,
        "county": county,
        "state": state,
        "fips": detail.get("fips"),
        "property_type": property_type,
        "property_use": detail.get("property_use"),
        "apn": detail.get("apn") or full.get("apn"),
        "latitude": subj_lat,
        "longitude": subj_lon,
        "subject_signals": {
            "has_flip_leg": subject_classified.get("has_flip_leg"),
            "mls_listed_now": subject_classified.get("mls_listed_now"),
            "flip_in_progress": subject_classified.get("flip_in_progress"),
        },
    }

    if subj_lat is None or subj_lon is None:
        caveats.append("No subject lat/lon — radius filter disabled; geography filters only.")

    # --- Neighbor sweep ---
    rung_log: list[dict] = []
    seen_ids: set[str] = {str(prop_id)}
    # id → enriched comp dossier
    dossiers: dict[str, dict] = {}
    details_opened = 0
    stopped_at = None
    year_tol_used = YEAR_TOLERANCE

    def _open_and_classify(
        pid: str, *, rung: str, in_nbhd: bool, ignore_cap: bool = False
    ) -> dict | None:
        nonlocal details_opened
        # The similar-comp search stops at MAX_DETAIL_OPENS. A sale inside the
        # pricing radius still gets a record so sale history and neighborhood exist.
        if not ignore_cap and details_opened >= MAX_DETAIL_OPENS:
            return None
        wrap = account.map_detail(pid, commit=True)
        details_opened += 1
        d = wrap.get("detail") if isinstance(wrap, dict) else None
        if not isinstance(d, dict):
            return None
        yb = d.get("years_built") or d.get("year_built")
        # Hard reject new construction even if filter slipped.
        try:
            if yb is not None and int(yb) >= _now().year - NEW_CONSTRUCTION_BUFFER_YEARS:
                return None
        except (TypeError, ValueError):
            pass
        cen = _parcel_centroid(d.get("parcel_boundary"))
        dist = None
        if cen and subj_lat is not None and subj_lon is not None:
            dist = round(_haversine_miles(float(subj_lat), float(subj_lon), cen[0], cen[1]), 3)
        classified = classify_record_for_comping(d)
        nb = d.get("neighborhood")
        nb_name = nb.get("name") if isinstance(nb, dict) else nb
        owner_info = d.get("owner_info") if isinstance(d.get("owner_info"), dict) else {}
        listing = _active_listing(d)
        return {
            "id": str(pid),
            "address": None,  # filled by caller from search row when available
            "gla": d.get("living_square_feet") or d.get("size"),
            "beds": d.get("bedrooms"),
            "baths": d.get("bathrooms"),
            "year_built": yb,
            "neighborhood": nb_name,
            "distance_miles": dist,
            "in_neighborhood": in_nbhd or (nb_name == neighborhood and bool(neighborhood)),
            "rung": rung,
            "classified": classified,
            "last_sale_date": d.get("last_sale_date"),
            "last_sale_price": d.get("last_sale_price"),
            "property_type": d.get("property_type"),
            "owner_info": owner_info,
            "owner_total_properties": owner_info.get("total_properties"),
            "absentee": bool(d.get("absenteeOwner") or False),
            "owner_is_investor": _owner_looks_investor(
                owner_info,
                absentee=bool(d.get("absenteeOwner")),
            ),
            "dom_sold": _dom_from_detail(d),
            "listing": listing,
            "new_construction_flag": (
                yb is not None and year_built is not None
                and abs(int(yb) - int(year_built)) > YEAR_TOLERANCE
            ),
        }

    def _counts(radius: float = RADIUS_MAX_MILES) -> tuple[int, int, int]:
        flips_nbhd = usable_nbhd = usable_radius = 0
        for doc in dossiers.values():
            cl = doc["classified"]
            has_flip = bool(cl.get("has_flip_leg"))
            has_signal = (
                has_flip
                or cl.get("has_rental_leg")
                or cl.get("has_wholesale_leg")
                or cl.get("has_wholetail_leg")
                or any(_candidate_ok(c) for c in (cl.get("arv_ppsf_candidates") or []))
                or any(_candidate_ok(c) for c in (cl.get("wholesale_ppsf_candidates") or []))
                or (doc.get("last_sale_price") and float(doc["last_sale_price"] or 0) >= MIN_SALE_PRICE)
            )
            if not has_signal:
                continue
            dist = doc.get("distance_miles")
            in_r = dist is None or dist <= radius
            if doc.get("in_neighborhood"):
                usable_nbhd += 1
                if has_flip:
                    flips_nbhd += 1
            if in_r:
                usable_radius += 1
        return flips_nbhd, usable_nbhd, usable_radius

    def _closest_first(rows: list[dict]) -> list[dict]:
        if subj_lat is None or subj_lon is None:
            return rows

        def _dist(row: dict) -> float:
            try:
                return _haversine_miles(
                    float(subj_lat), float(subj_lon),
                    float(row["latitude"]), float(row["longitude"]),
                )
            except (TypeError, ValueError, KeyError):
                return 999.0

        return sorted(rows, key=_dist)

    def _ingest_rows(
        rows: list[dict],
        *,
        rung: str,
        in_nbhd: bool,
        cap: int | None = None,
        mode: str = "",
    ) -> int:
        nonlocal details_opened
        opened_here = 0
        for row in _closest_first(rows):
            if details_opened >= MAX_DETAIL_OPENS:
                break
            if cap is not None and opened_here >= cap:
                break
            pid = str(row.get("id"))
            if pid in seen_ids:
                continue
            # Stop once this rung's geography already has its set. Don't open
            # the rest of the page just because the search returned them.
            if mode and opened_here:
                flips_nbhd, usable_nbhd, usable_radius = _counts(INCLUDE_RADIUS_MILES)
                if _enough(
                    mode=mode,
                    flips_in_nbhd=flips_nbhd,
                    usable_in_nbhd=usable_nbhd,
                    usable_in_radius=usable_radius,
                ):
                    break
            seen_ids.add(pid)
            doc = _open_and_classify(pid, rung=rung, in_nbhd=in_nbhd)
            if not doc:
                continue
            doc["address"] = row.get("address")
            doc["estimated_value"] = row.get("estimatedValue") or row.get("estimated_value")
            dist = doc.get("distance_miles")
            # Keep everything ≤ 3 mi for the radius ladder; farther is excluded.
            if dist is not None and dist > RADIUS_MAX_MILES:
                doc["excluded_radius"] = True
            dossiers[pid] = doc
            opened_here += 1
        return opened_here

    adjacent_zips: list[str] = []
    neighbor_nbhds_searched: list[str] = []
    waterfall = _build_waterfall(small_nbhd=small_nbhd, small_zip=small_zip)

    for mode, days in waterfall:
        if mode == "neighborhood" and not neighborhood:
            rung_log.append({"mode": mode, "days": days, "skipped": "no_neighborhood"})
            continue
        if mode == "zip" and not zip_code:
            rung_log.append({"mode": mode, "days": days, "skipped": "no_zip"})
            continue
        if mode == "county" and not (county and state):
            rung_log.append({"mode": mode, "days": days, "skipped": "no_county"})
            continue

        sold_after = _cut_date(days)
        filters = _base_filters(
            gla=gla_f,
            year_built=year_built,
            type_flags=type_flags,
            sold_after=sold_after,
            year_tol=year_tol_used,
        )
        query = _geo_query(
            mode=mode,
            neighborhood=neighborhood,
            state=state,
            zip_code=zip_code,
            county=county,
            filters=filters,
            extra_zips=adjacent_zips if mode == "zip" else None,
        )
        if not query.get("addresses"):
            rung_log.append({"mode": mode, "days": days, "skipped": "no_addresses"})
            continue

        try:
            got = account.map_search(query, limit=50)
        except CRMError as e:
            rung_log.append({"mode": mode, "days": days, "error": str(e)})
            continue

        props = got.get("properties") or []
        new_ids = [p for p in props if str(p.get("id")) not in seen_ids]
        cap = MAX_COUNTY_OPENS if mode == "county" else None
        opened_here = _ingest_rows(
            new_ids,
            rung=f"{mode}_{days}d",
            in_nbhd=(mode == "neighborhood"),
            cap=cap,
            mode=mode,
        )

        # Discover adjacent zips / neighbor nbhds from anything already inside 3 mi.
        for doc in dossiers.values():
            dist = doc.get("distance_miles")
            if dist is not None and dist > RADIUS_MAX_MILES:
                continue
            z = _parse_zip(doc.get("address"))
            if z and zip_code and z != zip_code and z not in adjacent_zips:
                adjacent_zips.append(z)
            nb = doc.get("neighborhood")
            if nb and neighborhood and nb != neighborhood:
                # tracked later for neighbor-nbhd sweeps
                pass

        flips_nbhd, usable_nbhd, usable_radius = _counts(RADIUS_MAX_MILES)
        rung_log.append({
            "mode": mode,
            "days": days,
            "search_total": got.get("total"),
            "search_shown": got.get("shown"),
            "new_opened": opened_here,
            "flips_in_nbhd": flips_nbhd,
            "usable_in_nbhd": usable_nbhd,
            "usable_in_radius": usable_radius,
            "radius_count_miles": RADIUS_MAX_MILES,
            "details_opened_cum": details_opened,
            "adjacent_zips_seen": list(adjacent_zips),
        })

        if _enough(
            mode=mode,
            flips_in_nbhd=flips_nbhd,
            usable_in_nbhd=usable_nbhd,
            usable_in_radius=usable_radius,
        ):
            stopped_at = f"{mode}_{days}d"
            break
    else:
        stopped_at = rung_log[-1]["mode"] + f"_{rung_log[-1]['days']}d" if rung_log else "empty"

    # A full neighborhood set stays in the neighborhood. Zip, county, and
    # neighbor sweeps only run when that set is still thin.
    nbhd_full = str(stopped_at or "").startswith("neighborhood")

    # Neighboring neighborhoods — only when the subject pocket is still thin.
    flips_nbhd, usable_nbhd, usable_radius = _counts(INCLUDE_RADIUS_MILES)
    need_neighbors = (
        not nbhd_full
        and usable_radius < MIN_USABLE_COMPS
        and details_opened < MAX_DETAIL_OPENS
    )
    if need_neighbors:
        nbhd_hits: dict[str, int] = {}
        for doc in dossiers.values():
            dist = doc.get("distance_miles")
            if dist is not None and dist > RADIUS_MAX_MILES:
                continue
            nb = doc.get("neighborhood")
            if not nb or nb == neighborhood:
                continue
            nbhd_hits[nb] = nbhd_hits.get(nb, 0) + 1
        ranked = sorted(nbhd_hits.items(), key=lambda kv: kv[1], reverse=True)[:MAX_NEIGHBOR_NBHD]
        for nb_name, _hit in ranked:
            if details_opened >= MAX_DETAIL_OPENS:
                break
            sold_after = _cut_date(183)
            filters = _base_filters(
                gla=gla_f,
                year_built=year_built,
                type_flags=type_flags,
                sold_after=sold_after,
                year_tol=year_tol_used,
            )
            query = _geo_query(
                mode="neighborhood",
                neighborhood=nb_name,
                state=state,
                zip_code=zip_code,
                county=county,
                filters=filters,
            )
            try:
                got = account.map_search(query, limit=25)
            except CRMError:
                continue
            opened_here = _ingest_rows(
                got.get("properties") or [],
                rung=f"neighbor_nbhd_{nb_name[:40]}_183d",
                in_nbhd=False,
            )
            neighbor_nbhds_searched.append(nb_name)
            rung_log.append({
                "mode": "neighbor_neighborhood",
                "neighborhood": nb_name,
                "days": 183,
                "search_total": got.get("total"),
                "new_opened": opened_here,
            })
        if neighbor_nbhds_searched:
            caveats.append(
                "Searched neighboring neighborhoods: " + ", ".join(neighbor_nbhds_searched)
            )

    # Adjacent zips — small zip or still thin after primary walk.
    flips_nbhd, usable_nbhd, usable_radius = _counts(INCLUDE_RADIUS_MILES)
    if (
        not nbhd_full
        and usable_radius < MIN_USABLE_COMPS
        and adjacent_zips
        and zip_code
    ):
        extras = [z for z in adjacent_zips if z != zip_code][:MAX_ADJACENT_ZIPS]
        if extras and details_opened < MAX_DETAIL_OPENS:
            sold_after = _cut_date(183)
            filters = _base_filters(
                gla=gla_f,
                year_built=year_built,
                type_flags=type_flags,
                sold_after=sold_after,
                year_tol=year_tol_used,
            )
            # Search each adjacent zip directly (more reliable than filter-only).
            for az in extras:
                if details_opened >= MAX_DETAIL_OPENS:
                    break
                query = _geo_query(
                    mode="zip",
                    neighborhood=None,
                    state=state,
                    zip_code=az,
                    county=county,
                    filters=filters,
                )
                try:
                    got = account.map_search(query, limit=25)
                except CRMError:
                    continue
                opened_here = _ingest_rows(
                    got.get("properties") or [],
                    rung=f"adjacent_zip_{az}_183d",
                    in_nbhd=False,
                )
                rung_log.append({
                    "mode": "adjacent_zip",
                    "zip": az,
                    "days": 183,
                    "search_total": got.get("total"),
                    "new_opened": opened_here,
                })
            caveats.append("Pulled adjacent zips: " + ", ".join(extras))

    # --- Area inventory in a radius box (matches SiftMap "next to subject") ---
    # Count = full API total. Sale $ avgs need detail opens (list payload has no deed price).
    # Use the same ~9mo window as comps so "since spring" map views (~65 near Quail) match.
    AREA_TXN_DAYS = COMP_LOOKBACK_DAYS
    area_txn_rows: list[dict] = []
    value_skipped = 0
    similar_capped = False
    radius_unopened = 0
    area_glas_all: list[float] = []
    area_search_total: int | None = None
    area_sold_after = _cut_date(AREA_TXN_DAYS)
    area_map_rows: list[dict] = []
    if subj_lat is not None and subj_lon is not None:
        area_filters = {
            **type_flags,
            "extra_last_sale_date_min": area_sold_after,
            "extra_last_sale_value_min": MIN_SALE_PRICE,
            "extra_is_last_sale_interfamily": False,
        }
        area_query = {
            "polygon": _radius_polygon(float(subj_lat), float(subj_lon), AREA_RADIUS_MILES),
            "filters": area_filters,
            "with_boundaries": False,
        }
        area_search_total, area_map_rows = _map_search_pages(
            account, area_query, max_rows=max(200, MAX_AREA_TXN_OPENS)
        )
        similar_capped = details_opened >= MAX_DETAIL_OPENS
        for row in area_map_rows:
            try:
                sf = float(row.get("squareFeet") or 0)
            except (TypeError, ValueError):
                sf = 0
            if sf > 200:
                area_glas_all.append(sf)

        def _pin_miles(row: dict) -> float:
            if row.get("latitude") is None or row.get("longitude") is None:
                return 999.0
            try:
                return _haversine_miles(
                    float(subj_lat), float(subj_lon),
                    float(row["latitude"]), float(row["longitude"]),
                )
            except (TypeError, ValueError):
                return 999.0

        radius_new_opens = 0
        radius_unopened = 0
        for row in sorted(area_map_rows, key=_pin_miles):
            pid = str(row.get("id"))
            if pid == str(prop_id):
                continue
            pin_dist = _pin_miles(row)
            if pin_dist <= 900 and pin_dist > AREA_RADIUS_MILES + 0.15:
                continue
            if pid in dossiers:
                doc = dossiers[pid]
            else:
                if radius_new_opens >= MAX_AREA_TXN_OPENS:
                    radius_unopened += 1
                    continue
                seen_ids.add(pid)
                doc = _open_and_classify(
                    pid,
                    rung=f"area_txn_r{AREA_RADIUS_MILES}mi_183d",
                    in_nbhd=False,
                    ignore_cap=True,
                )
                radius_new_opens += 1
                if not doc:
                    continue
                doc["address"] = row.get("address")
                doc["estimated_value"] = row.get("estimatedValue") or row.get("estimated_value")
                dossiers[pid] = doc
            dist = doc.get("distance_miles")
            if dist is None and row.get("latitude") is not None and row.get("longitude") is not None:
                try:
                    dist = round(
                        _haversine_miles(
                            float(subj_lat), float(subj_lon),
                            float(row["latitude"]), float(row["longitude"]),
                        ),
                        3,
                    )
                    doc["distance_miles"] = dist
                except (TypeError, ValueError):
                    dist = None
            if dist is not None and dist > AREA_RADIUS_MILES + 0.15:
                continue
            if doc.get("estimated_value") in (None, ""):
                doc["estimated_value"] = row.get("estimatedValue") or row.get("estimated_value")
            if not _same_value_pocket(doc.get("estimated_value"), subject_avm):
                continue
            tagged = (doc.get("classified") or {}).get("tagged_history") or []
            if not tagged:
                continue
            leg = tagged[-1]
            tags = set(leg.get("tags") or [])
            if tags & {"INTERFAMILY", "INSTITUTIONAL_BUYER"}:
                continue
            if not _leg_ok(leg):
                continue
            if not _within_days(leg.get("sale_date"), AREA_TXN_DAYS):
                continue
            try:
                price = float(leg.get("sale_price") or 0)
            except (TypeError, ValueError):
                continue
            if price < MIN_SALE_PRICE or price > MAX_SALE_PRICE_SFR:
                continue
            if not _price_fits_house(price, doc.get("estimated_value")):
                value_skipped += 1
                continue
            gla_row = doc.get("gla") or row.get("squareFeet")
            try:
                gla_row_f = float(gla_row) if gla_row else None
            except (TypeError, ValueError):
                gla_row_f = None
            if gla_row_f is not None and gla_row_f < 200:
                gla_row_f = None
            if any(r.get("comp_id") == pid for r in area_txn_rows):
                continue
            area_txn_rows.append({
                "comp_id": pid,
                "address": doc.get("address") or row.get("address"),
                "sale_price": price,
                "sale_date": leg.get("sale_date"),
                "gla": gla_row_f,
                "buyer_name": leg.get("buyer_name"),
                "distance_miles": dist,
                "in_neighborhood": bool(doc.get("in_neighborhood")),
                "tags": sorted(tags),
            })
        rung_log.append({
            "mode": f"area_txn_radius_{AREA_RADIUS_MILES}mi",
            "days": AREA_TXN_DAYS,
            "search_total": area_search_total,
            "map_rows_paged": len(area_map_rows),
            "txns_priced": len(area_txn_rows),
        })
    else:
        caveats.append("No subject lat/lon — skipped radius area sale inventory.")

    txn_prices = [float(r["sale_price"]) for r in area_txn_rows]
    txn_glas = [float(r["gla"]) for r in area_txn_rows if r.get("gla")]
    area_avg_sale = round(sum(txn_prices) / len(txn_prices), 0) if txn_prices else None
    area_avg_gla_sold = round(sum(txn_glas) / len(txn_glas), 0) if txn_glas else None
    inv_glas = area_glas_all or txn_glas
    area_avg_gla = round(sum(inv_glas) / len(inv_glas), 0) if inv_glas else area_avg_gla_sold
    gla_vs_area_pct = None
    gla_outlier = False
    if area_avg_gla and gla_f:
        gla_vs_area_pct = round((gla_f - area_avg_gla) / area_avg_gla * 100, 1)
        gla_outlier = abs(gla_vs_area_pct) >= AREA_GLA_OUTLIER_PCT
        if gla_outlier:
            caveats.append(
                f"Subject GLA {int(gla_f):,} sqft is {gla_vs_area_pct:+.0f}% vs area average "
                f"{int(area_avg_gla):,} sqft — verify size before trusting PPSF."
            )
    area_txn_count = area_search_total if area_search_total is not None else len(area_txn_rows)
    area_context = {
        "sample_n": len(inv_glas) if inv_glas else 0,
        "avg_gla": area_avg_gla,
        "avg_estimated_value": None,
        "subject_gla": gla_f,
        "subject_vs_avg_gla_pct": gla_vs_area_pct,
        "gla_outlier": gla_outlier,
        "radius_miles": AREA_RADIUS_MILES,
        "transactions_6mo": {
            "count": area_txn_count,
            "priced_sample_n": len(area_txn_rows),
            "avg_sale_price": area_avg_sale,
            "avg_gla": area_avg_gla_sold,
            "lookback_days": AREA_TXN_DAYS,
            "radius_miles": AREA_RADIUS_MILES,
            "note": (
                f"Arms-length SFR sales within {AREA_RADIUS_MILES} mi "
                "(no interfamily); avgs from opened sample"
            ),
            "candidates": _by_priority(area_txn_rows)[:25],
        },
    }


    # --- MLS sold pass (nbhd + zip) — recent closed sales, then validate ---
    # A full neighborhood set already has its numbers. Don't open another page.
    mls_sold_opened = 0
    for mode in ("neighborhood", "zip"):
        if nbhd_full:
            break
        if details_opened >= MAX_DETAIL_OPENS or mls_sold_opened >= MAX_MLS_SOLD_OPENS:
            break
        if mode == "neighborhood" and not neighborhood:
            continue
        if mode == "zip" and not zip_code:
            continue
        sold_after = _cut_date(183)
        filters = _base_filters(
            gla=gla_f,
            year_built=year_built,
            type_flags=type_flags,
            sold_after=sold_after,
            year_tol=year_tol_used,
        )
        filters["extra_mls_status"] = ["sold"]
        filters["extra_sold_date_min"] = sold_after
        query = _geo_query(
            mode=mode,
            neighborhood=neighborhood if mode == "neighborhood" else None,
            state=state,
            zip_code=zip_code,
            county=county,
            filters=filters,
        )
        try:
            got = account.map_search(query, limit=25)
        except CRMError:
            continue
        opened_here = _ingest_rows(
            got.get("properties") or [],
            rung=f"mls_sold_{mode}_183d",
            in_nbhd=(mode == "neighborhood"),
            cap=MAX_MLS_SOLD_OPENS - mls_sold_opened,
            mode=mode,
        )
        mls_sold_opened += opened_here
        rung_log.append({
            "mode": f"mls_sold_{mode}",
            "days": 183,
            "search_total": got.get("total"),
            "new_opened": opened_here,
        })

    # --- Active / pending listings in same radius box (asks from map search) ---
    listing_rows: list[dict] = []
    listing_search_total: int | None = None
    if subj_lat is not None and subj_lon is not None:
        list_filters = {
            **type_flags,
            "extra_mls_status": ["listed", "pending"],
        }
        list_query = {
            "polygon": _radius_polygon(float(subj_lat), float(subj_lon), AREA_RADIUS_MILES),
            "filters": list_filters,
        }
        listing_search_total, list_map_rows = _map_search_pages(
            account, list_query, max_rows=MAX_LISTING_OPENS
        )
        for row in list_map_rows:
            if len(listing_rows) >= MAX_LISTING_OPENS:
                break
            pid = str(row.get("id"))
            if pid == str(prop_id):
                continue
            try:
                ask = float(row.get("mlsListingPrice") or 0)
            except (TypeError, ValueError):
                ask = 0
            dist = None
            if row.get("latitude") is not None and row.get("longitude") is not None:
                try:
                    dist = round(
                        _haversine_miles(
                            float(subj_lat), float(subj_lon),
                            float(row["latitude"]), float(row["longitude"]),
                        ),
                        3,
                    )
                except (TypeError, ValueError):
                    dist = None
            if dist is not None and dist > AREA_RADIUS_MILES + 0.15:
                continue
            status = (
                "Pending" if row.get("mlsPending")
                else "Active" if (row.get("mlsListed") or row.get("mlsActive"))
                else "Listed"
            )
            gla_list = None
            try:
                gla_list = float(row.get("squareFeet") or 0) or None
            except (TypeError, ValueError):
                gla_list = None
            ppsf = None
            if ask and gla_list and gla_list > 200:
                ppsf = round(ask / gla_list, 2)
            days_listed = None
            # Optional detail for DOM when already open or free budget remains.
            if pid in dossiers and (dossiers[pid].get("listing") or {}).get("days_listed") is not None:
                days_listed = dossiers[pid]["listing"].get("days_listed")
                if dossiers[pid].get("listing", {}).get("list_price"):
                    ask = float(dossiers[pid]["listing"]["list_price"]) or ask
            if ask < MIN_SALE_PRICE:
                continue
            if not _same_value_pocket(row.get("estimatedValue") or row.get("estimated_value"), subject_avm):
                continue
            listing_rows.append({
                "comp_id": pid,
                "address": row.get("address"),
                "estimated_value": row.get("estimatedValue") or row.get("estimated_value"),
                "list_price": ask,
                "status": status,
                "days_listed": days_listed,
                "ppsf": ppsf,
                "gla": gla_list,
                "distance_miles": dist,
                "in_neighborhood": bool(
                    (dossiers.get(pid) or {}).get("in_neighborhood")
                    or _same_neighborhood(row.get("neighborhood"), neighborhood)
                ),
            })
        rung_log.append({
            "mode": f"mls_listed_pending_radius_{AREA_RADIUS_MILES}mi",
            "search_total": listing_search_total,
            "listings_kept": len(listing_rows),
        })
    else:
        caveats.append("No subject lat/lon — skipped radius listing inventory.")



    # Last-resort: if still thin, one county pass with relaxed year ±15.
    flips_nbhd, usable_nbhd, usable_radius = _counts(RADIUS_MAX_MILES)
    if usable_radius < MIN_USABLE_COMPS and county and state and year_tol_used == YEAR_TOLERANCE:
        year_tol_used = YEAR_TOLERANCE_RELAXED
        sold_after = _cut_date(183)
        filters = _base_filters(
            gla=gla_f,
            year_built=year_built,
            type_flags=type_flags,
            sold_after=sold_after,
            year_tol=year_tol_used,
        )
        query = _geo_query(
            mode="county",
            neighborhood=neighborhood,
            state=state,
            zip_code=zip_code,
            county=county,
            filters=filters,
        )
        try:
            got = account.map_search(query, limit=50)
            opened_here = _ingest_rows(
                got.get("properties") or [],
                rung="county_183d_year15",
                in_nbhd=False,
                cap=MAX_COUNTY_OPENS,
            )
            flips_nbhd, usable_nbhd, usable_radius = _counts(RADIUS_MAX_MILES)
            rung_log.append({
                "mode": "county",
                "days": 183,
                "year_tol": 15,
                "search_total": got.get("total"),
                "usable_in_radius": usable_radius,
                "new_opened": opened_here,
                "note": "relaxed_year_built",
            })
            stopped_at = "county_183d_year15"
            caveats.append("Relaxed year-built to ±15 after thin ±10 set.")
        except CRMError as e:
            caveats.append(f"Relaxed year pass failed: {e}")

    # Radius ladder 1 → 1.5 → 2 → 3 mi — smallest ring with enough recent sales.
    # Price that ring. Do not widen it just because more sales exist past it.
    tight_radius = _pick_radius(dossiers)
    active_radius = tight_radius if nbhd_full else max(tight_radius, INCLUDE_RADIUS_MILES)
    for doc in dossiers.values():
        dist = doc.get("distance_miles")
        if dist is not None and dist > active_radius and not doc.get("in_neighborhood"):
            doc["excluded_radius"] = True
        elif dist is not None and dist <= active_radius:
            doc["excluded_radius"] = False

    if tight_radius > RADIUS_LADDER_MILES[0]:
        caveats.append(
            f"Tight ring needed {tight_radius} mi (ladder {list(RADIUS_LADDER_MILES)}); "
            f"pricing includes out to {active_radius} mi."
        )
    elif active_radius > tight_radius:
        caveats.append(
            f"Pricing includes comps out to {active_radius} mi "
            f"(tight ring had enough at {tight_radius} mi)."
        )

    # --- Bucket pricing ---
    arv_rows: list[dict] = []
    wh_rows: list[dict] = []
    asis_rows: list[dict] = []
    market_rows: list[dict] = []
    flip_in_progress_any = bool(subject_classified.get("flip_in_progress"))
    pocket_skipped = 0

    for doc in dossiers.values():
        if doc.get("excluded_radius"):
            continue
        dist = doc.get("distance_miles")
        if dist is not None and dist > active_radius and not doc.get("in_neighborhood"):
            continue
        if not _same_value_pocket(doc.get("estimated_value"), subject_avm):
            pocket_skipped += 1
            continue
        cl = doc["classified"]
        if cl.get("flip_in_progress"):
            flip_in_progress_any = True

        wh_local = [
            c for c in (cl.get("wholesale_ppsf_candidates") or [])
            if _candidate_ok(c, max_age_days=FLIP_BUY_LOOKBACK_DAYS)
        ]
        wh_local_prices = [float(c["sale_price"]) for c in wh_local if c.get("sale_price")]

        tagged = cl.get("tagged_history") or []

        # ARV is the resale after a real flip buy. A $100 deed, an iBuyer purchase,
        # or a resale that never cleared the buy is a wholesale, not a rehab exit.
        for i, leg in enumerate(tagged):
            tags = set(leg.get("tags") or [])
            if "FLIP" not in tags or i + 1 >= len(tagged):
                continue
            if "INSTITUTIONAL_BUYER" in tags or is_institutional(leg.get("buyer_name")):
                continue
            try:
                buy_price = float(leg.get("sale_price") or 0)
            except (TypeError, ValueError):
                buy_price = 0
            if buy_price < MIN_SALE_PRICE:
                continue
            sale_leg = tagged[i + 1]
            if is_institutional(sale_leg.get("buyer_name")) or is_institutional(sale_leg.get("seller_name")):
                continue
            c = {
                "sale_price": sale_leg.get("sale_price"),
                "sale_date": sale_leg.get("sale_date"),
                "buyer_name": sale_leg.get("buyer_name"),
                "ppsf": None,
            }
            try:
                g = float(doc.get("gla") or 0) or None
                if g and sale_leg.get("sale_price"):
                    c["ppsf"] = round(float(sale_leg["sale_price"]) / g, 2)
            except (TypeError, ValueError):
                pass
            if not _candidate_ok(c, max_age_days=COMP_LOOKBACK_DAYS):
                continue
            try:
                sp = float(c.get("sale_price") or 0)
            except (TypeError, ValueError):
                continue
            if sp < buy_price * 1.15:
                continue
            if not _price_fits_house(sp, doc.get("estimated_value")):
                value_skipped += 1
                continue
            real_buys = [p for p in wh_local_prices if p >= MIN_SALE_PRICE]
            if real_buys and sp < min(real_buys) * 1.15:
                continue
            arv_rows.append({
                **c,
                "comp_id": doc["id"],
                "address": doc.get("address"),
                "distance_miles": dist,
                "in_neighborhood": bool(doc.get("in_neighborhood")),
                "gla": doc.get("gla"),
                "year_built": doc.get("year_built"),
                "sub_type": "Post-Flip LLC",
                "comp_type": "ARV",
                "rung": doc.get("rung"),
            })

        for c in wh_local:
            # Skip institutional "flips" (bank/GSE) — not wholesale comps.
            if is_institutional(c.get("buyer_name")):
                continue
            tag = c.get("tag") or "FLIP"
            sub = {
                "FLIP": "Flip Acquisition",
                "WHOLESALE": "Wholesale Original Buy",
                "WHOLETAIL": "Wholetail Acquisition",
            }.get(tag, "Flip Acquisition")
            wh_rows.append({
                **c,
                "comp_id": doc["id"],
                "address": doc.get("address"),
                "distance_miles": dist,
                "in_neighborhood": bool(doc.get("in_neighborhood")),
                "gla": doc.get("gla"),
                "year_built": doc.get("year_built"),
                "sub_type": sub,
                "comp_type": "WHOLESALE",
                "rung": doc.get("rung"),
            })

        # As-is = rental / corp investor buys.
        # Market = any recent sale to an individual (Tyler→Tammy), including REO→owner.
        # Only exclude true post-flip LLC resales (those are ARV).
        for i, leg in enumerate(tagged):
            tags = set(leg.get("tags") or [])
            if not _leg_ok(leg):
                continue
            if not _within_days(leg.get("sale_date"), COMP_LOOKBACK_DAYS):
                continue
            if not _price_fits_house(leg.get("sale_price"), doc.get("estimated_value")):
                value_skipped += 1
                continue
            ppsf = None
            try:
                g = float(doc.get("gla") or 0) or None
                if g and leg.get("sale_price"):
                    ppsf = round(float(leg["sale_price"]) / g, 2)
            except (TypeError, ValueError):
                ppsf = None
            if not _ppsf_sane(ppsf, leg.get("sale_price")):
                continue
            buyer = leg.get("buyer_name")
            base = {
                "sale_price": leg.get("sale_price"),
                "sale_date": leg.get("sale_date"),
                "ppsf": ppsf,
                "buyer_name": buyer,
                "comp_id": doc["id"],
                "address": doc.get("address"),
                "distance_miles": dist,
                "in_neighborhood": bool(doc.get("in_neighborhood")),
                "gla": doc.get("gla"),
                "year_built": doc.get("year_built"),
                "rung": doc.get("rung"),
            }
            if "RENTAL" in tags:
                asis_rows.append({
                    **base,
                    "sub_type": "Rental Cash" if leg.get("is_cash_sale") else "Rental Financed",
                    "comp_type": "AS_IS",
                })
                continue

            prev = tagged[i - 1] if i > 0 else None
            prev_tags = set((prev or {}).get("tags") or [])
            # Investor flip exit (LLC/corp flipper resale) → ARV above.
            # If the exit buyer is an individual end-buyer, also count as market
            # (same sale informs both "what flippers sold for" and retail).
            post_investor_flip = (
                "FLIP" in prev_tags
                and "INSTITUTIONAL_BUYER" not in prev_tags
                and not is_institutional((prev or {}).get("buyer_name"))
                and (
                    "CORPORATION_BUYER" in prev_tags
                    or is_corporation((prev or {}).get("buyer_name"))
                )
            )

            corp = "CORPORATION_BUYER" in tags or is_corporation(buyer)
            if corp or is_institutional(buyer):
                if not (tags & {"WHOLESALE", "WHOLETAIL", "FLIP"}):
                    asis_rows.append({
                        **base,
                        "sub_type": "Investor Buy",
                        "comp_type": "AS_IS",
                    })
                continue

            # Individual buyer = market unless portfolio says investor (personal name).
            # A resale after a $100 deed is a wholesale exit, not a homeowner sale.
            try:
                prior_buy = float((prev or {}).get("sale_price") or 0)
            except (TypeError, ValueError):
                prior_buy = 0
            if prev_tags & {"FLIP", "WHOLESALE", "WHOLETAIL"} and prior_buy < MIN_SALE_PRICE:
                continue
            if tags & {"WHOLESALE", "WHOLETAIL", "FLIP"}:
                continue
            if doc.get("owner_is_investor"):
                asis_rows.append({
                    **base,
                    "sub_type": "Investor (personal name / portfolio)",
                    "comp_type": "AS_IS",
                    "owner_total_properties": doc.get("owner_total_properties"),
                })
                continue
            market_rows.append({
                **base,
                "sub_type": (
                    "Flip Exit (retail)" if post_investor_flip
                    else "MLS Sale" if "MLS" in tags
                    else "Homeowner Sale"
                ),
                "comp_type": "MARKET",
                "dom": doc.get("dom_sold"),
                "owner_total_properties": doc.get("owner_total_properties"),
            })

    # Dedup by (comp_id, sale_date, comp_type)
    def _dedup(rows: list[dict]) -> list[dict]:
        seen: set[tuple] = set()
        out: list[dict] = []
        for r in rows:
            key = (r.get("comp_id"), r.get("sale_date"), r.get("comp_type"), r.get("sale_price"))
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
        return out

    arv_rows = _dedup(arv_rows)
    wh_rows = _dedup(wh_rows)
    asis_rows = _dedup(asis_rows)
    market_rows = _dedup(market_rows)

    # Closest first. At a similar distance, the newer sale ranks higher.
    arv_rows = _by_priority(arv_rows)
    wh_rows = _by_priority(wh_rows)
    asis_rows = _by_priority(asis_rows)
    market_rows = _by_priority(market_rows)
    if pocket_skipped:
        caveats.append(
            f"Left out {pocket_skipped} sales whose estimated value is outside "
            f"this house's range (±{int(AVM_BAND * 100)}%)."
        )
    if value_skipped:
        caveats.append(
            f"Left out {value_skipped} sales priced at more than double "
            "that house's own estimated value."
        )

    # Mark same-size comps (* on the board) before bucketing.
    for rows in (arv_rows, wh_rows, asis_rows, market_rows):
        for r in rows:
            r["gla_in_range"] = _gla_in_range(r.get("gla"), gla_f)

    area_avg_gla = area_context.get("avg_gla")
    gla_outlier = bool(area_context.get("gla_outlier"))
    try:
        area_avg_gla_f = float(area_avg_gla) if area_avg_gla else None
    except (TypeError, ValueError):
        area_avg_gla_f = None

    area_txn_candidates = (area_context.get("transactions_6mo") or {}).get("candidates") or []
    for r in area_txn_candidates:
        r["gla_in_range"] = _gla_in_range(r.get("gla"), gla_f)
    local_gla_rate = _derive_marginal_gla_rate(area_txn_candidates)

    listing_rows = [
        r for r in listing_rows
        if _same_value_pocket(r.get("estimated_value"), subject_avm)
    ]
    listing_rows = _by_priority(listing_rows)
    for r in listing_rows:
        r["gla_in_range"] = _gla_in_range(r.get("gla"), gla_f)
        if r.get("ppsf") is None and r.get("list_price") and r.get("gla"):
            try:
                r["ppsf"] = round(float(r["list_price"]) / float(r["gla"]), 2)
            except (TypeError, ValueError, ZeroDivisionError):
                pass

    def _bucket(rows: list[dict], *, price_key: str = "sale_price") -> dict:
        sized = _bucket_anchors(
            rows,
            subject_gla=gla_f,
            area_avg_gla=area_avg_gla_f,
            price_key=price_key,
            local_gla_rate=local_gla_rate,
        )
        prices = []
        for r in rows:
            try:
                prices.append(float(r[price_key]))
            except (TypeError, ValueError, KeyError):
                continue
        return {
            "count": len([r for r in rows if r.get("ppsf") or r.get(price_key)]),
            "avg_sale_price": _mean(prices),
            "subject_gla": gla_f,
            "candidates": rows[:25],
            "addresses": [r.get("address") for r in rows[:25] if r.get("address")],
            **sized,
        }

    arv_bucket = _bucket(arv_rows)
    market_bucket = _bucket(market_rows)
    asis_bucket = _bucket(asis_rows)
    wh_bucket = _bucket(wh_rows)
    wholesale_source = "real_comps"
    if not wh_rows:
        if arv_bucket.get("median_ppsf"):
            wholesale_source = "formula_fallback"
            # Wholesale ≈ 55% of ARV $/sqft, same pricing basis as ARV.
            fake_wh = [
                {
                    **r,
                    "sale_price": (float(r["sale_price"]) * 0.55)
                    if r.get("sale_price") else None,
                    "ppsf": (float(r["ppsf"]) * 0.55) if r.get("ppsf") else None,
                }
                for r in arv_rows
                if r.get("gla")
            ]
            wh_bucket = _bucket(fake_wh)
            caveats.append("No wholesale buys in set — fell back to ARV × 55%.")
        else:
            wholesale_source = "none"
            caveats.append("No wholesale buys and no ARV — cannot formula-fallback.")
    wh_bucket["source"] = wholesale_source

    list_bucket = _bucket(listing_rows, price_key="list_price")

    arv_ppsfs = [float(r["ppsf"]) for r in arv_rows if r.get("ppsf")]
    market_ppsfs = [float(r["ppsf"]) for r in market_rows if r.get("ppsf")]
    arv_med = arv_bucket.get("median_ppsf")
    market_med = market_bucket.get("median_ppsf")
    asis_med = asis_bucket.get("median_ppsf")

    usable_count = len({
        r.get("comp_id")
        for r in arv_rows + wh_rows + asis_rows + market_rows
        if r.get("comp_id")
    })
    thin_market = usable_count < MIN_USABLE_COMPS
    if thin_market:
        caveats.append(
            "Thin market: fewer than 3 usable comps within filters/radius. "
            "Do not invent value — market manually or skip; high risk to create the comps."
        )
    if not arv_ppsfs:
        caveats.append("No flip-resale ARV candidates after filters.")
    if not market_ppsfs:
        caveats.append("No homeowner/retail market sales in set — market average unavailable.")
    comps_in_gla_range = len({
        r.get("comp_id")
        for r in arv_rows + wh_rows + asis_rows + market_rows
        if r.get("gla_in_range") and r.get("comp_id")
    })
    buckets_gla_adjusted = [
        name for name, b in (
            ("arv", arv_bucket), ("market", market_bucket),
            ("as_is", asis_bucket), ("wholesale", wh_bucket),
        )
        if b.get("pricing_basis") == "gla_adjusted_comps"
    ]
    if buckets_gla_adjusted and comps_in_gla_range == 0:
        caveats.append(
            f"No sold comps within ±{GLA_TOLERANCE} sqft — "
            "GLA-adjusted smaller sales (appraisal/CMA marginal $/sqft)."
        )
    if radius_unopened:
        caveats.append(
            f"Left {radius_unopened} sales inside {AREA_RADIUS_MILES:g} mi without a full record."
        )
    elif similar_capped:
        caveats.append(
            f"Similar-comp search hit {MAX_DETAIL_OPENS} records. "
            f"Sales inside {AREA_RADIUS_MILES:g} mi were still opened."
        )

    market_premium = None
    if arv_med and market_med and market_med > 0:
        market_premium = round((arv_med - market_med) / market_med * 100, 1)
    elif arv_med and asis_med and asis_med > 0:
        market_premium = round((arv_med - asis_med) / asis_med * 100, 1)

    dom_vals: list[int] = []
    for r in market_rows + asis_rows + arv_rows:
        if r.get("dom") is not None:
            try:
                dom_vals.append(int(r["dom"]))
            except (TypeError, ValueError):
                pass
    for doc in dossiers.values():
        if doc.get("excluded_radius"):
            continue
        dist = doc.get("distance_miles")
        if dist is not None and dist > active_radius and not doc.get("in_neighborhood"):
            continue
        if doc.get("dom_sold") is not None:
            try:
                dom_vals.append(int(doc["dom_sold"]))
            except (TypeError, ValueError):
                pass
    avg_dom = round(sum(dom_vals) / len(dom_vals), 0) if dom_vals else None

    size_adjustment = {
        "gla_outlier": gla_outlier,
        "subject_gla": gla_f,
        "area_avg_gla": area_avg_gla_f,
        "subject_vs_avg_gla_pct": area_context.get("subject_vs_avg_gla_pct"),
        "overage_factor": OVERAGE_PPSF_FACTOR,
        "comps_in_gla_range": comps_in_gla_range,
        "buckets_gla_adjusted": buckets_gla_adjusted,
        "marginal_gla_rate": local_gla_rate or (
            round(float(market_med) * OVERAGE_PPSF_FACTOR, 2) if market_med else None
        ),
        "marginal_gla_rate_source": (
            "local_regression" if local_gla_rate
            else f"starter_{int(OVERAGE_PPSF_FACTOR * 100)}pct_of_ppsf"
        ),
        "method": (
            f"Prefer sold comps within ±{GLA_TOLERANCE} sqft — no GLA haircut. "
            f"Otherwise adjust each comp toward subject at marginal GLA $/sqft "
            f"(local regression when available, else {int(OVERAGE_PPSF_FACTOR * 100)}% of "
            "avg PPSF — appraisal/CMA starter band ~30–50%)."
        ),
    }

    summary = {
        "ok": True,
        "exit_code": 0,
        "address": address,
        "crm_uuid": crm_uuid,
        "property_id": prop_id,
        "disclosure": disclosure,
        "subject": subject,
        "arv": arv_bucket,
        "market": {
            **market_bucket,
            "note": "Homeowner/retail sold comps (often MLS) — general market sales average",
        },
        "as_is": asis_bucket,
        "wholesale": wh_bucket,
        "listings": {
            **list_bucket,
            "count": len(listing_rows),
            "search_total": listing_search_total,
            "radius_miles": AREA_RADIUS_MILES,
            "avg_list_price": list_bucket.get("avg_sale_price"),
            "median_list_on_subject": list_bucket.get("anchor_value"),
            "median_list_ppsf": list_bucket.get("median_ppsf"),
            "note": "Asking prices only — not sold comps; can price-cut.",
        },
        "dom": {
            "avg_days_on_market": avg_dom,
            "count": len(dom_vals),
        },
        "size_adjustment": size_adjustment,
        "area_context": area_context,
        "comp_analysis": {
            "market_premium_pct": market_premium,
            "usable_comp_properties": usable_count,
            "flips_in_nbhd": flips_nbhd,
        },
        "signals": {
            "has_flip_leg": any(d["classified"].get("has_flip_leg") for d in dossiers.values()),
            "has_wholesale_leg": any(d["classified"].get("has_wholesale_leg") for d in dossiers.values()),
            "has_wholetail_leg": any(d["classified"].get("has_wholetail_leg") for d in dossiers.values()),
            "has_rental_leg": any(d["classified"].get("has_rental_leg") for d in dossiers.values()),
            "mls_listed_now": any(d["classified"].get("mls_listed_now") for d in dossiers.values()),
            "flip_in_progress": flip_in_progress_any,
        },
        "inventory": inventory,
        "search": {
            "waterfall": rung_log,
            "stopped_at": stopped_at,
            "gla_tolerance": GLA_TOLERANCE,
            "year_tolerance": year_tol_used,
            "radius_miles": active_radius,
            "radius_ladder_miles": list(RADIUS_LADDER_MILES),
            "adjacent_zips": adjacent_zips[:MAX_ADJACENT_ZIPS],
            "neighbor_neighborhoods": neighbor_nbhds_searched,
            "type_filters": type_flags,
            "details_opened": details_opened,
            "candidates_kept": len([d for d in dossiers.values() if not d.get("excluded_radius")]),
            "candidates_excluded_radius": len([d for d in dossiers.values() if d.get("excluded_radius")]),
        },
        "usable_count": usable_count,
        "thin_market": thin_market,
        "caveats": caveats,
        "charged": detail_wrap.get("charged"),
        "discipline": {
            "same_asset_class": True,
            "no_condo_for_sfr": "type_condo" not in type_flags or property_type and "condo" in str(property_type).lower(),
            "exclude_new_construction": True,
            "prefer_flips_for_arv_and_wholesale": True,
            "land_out_of_scope": True,
        },
    }

    note = _note_text(address, summary)
    summary["board_note"] = note
    summary["_attach_text"] = note
    if post_note and crm_uuid:
        summary["note_write"] = account.add_note(crm_uuid, note, commit=commit_note)
    elif post_note and not crm_uuid:
        summary["caveats"].append("No CRM record — skipped message board post.")
        summary["note_write"] = None

    return summary


def run_safely(address: str, **kwargs: Any) -> dict:
    try:
        return run_comps(address, **kwargs)
    except DataSiftAuthError as e:
        return {"ok": False, "exit_code": 2, "error": "auth", "detail": str(e),
                "fix": "Set DATASIFT_API_KEY in .env or Fly secrets."}
    except CRMError as e:
        return {"ok": False, "exit_code": 1, "error": "crm", "detail": str(e),
                "fix": f"Check {PORTAL_URL}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "exit_code": 1, "error": type(e).__name__, "detail": str(e)}


def main() -> int:
    p = argparse.ArgumentParser(description="Three-stage comps via DataSift SiftMap")
    p.add_argument("address")
    p.add_argument("--commit-map", action="store_true", help="Spend usage to open SiftMap detail")
    p.add_argument("--commit-note", action="store_true", help="Post summary to CRM message board")
    p.add_argument("--no-note", action="store_true", help="Playbook mode: do not write the board")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    out = run_safely(
        args.address,
        post_note=not args.no_note,
        commit_map=args.commit_map,
        commit_note=args.commit_note,
    )
    print(json.dumps(out, indent=2, default=str))
    return int(out.get("exit_code") or 0)


if __name__ == "__main__":
    raise SystemExit(main())
