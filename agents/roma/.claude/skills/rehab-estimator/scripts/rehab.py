"""Quick rehab estimator — FCRE $/sqft matrix + CapEx / site-extras add-ons.

In-account: read Default Build CapEx / condition custom fields + message board
(pool, fence, rewire, flood/water damage). Not in account: SiftMap for GLA +
estimatedValue. CapEx unknown unless the operator passes it. Rough MAO uses
estimatedValue when ARV is missing (holding costs not in formula). Posts a signed
board note when the record exists and commit_note=true.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


def _find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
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
from deal_packet import max_offer, percent  # noqa: E402

SCENARIOS = (
    ("lipstick", 15, "Interior cosmetic — paint, hardware, fixtures, clean; CapEx separate"),
    ("medium", 25, "Interior refresh — kitchen/bath/flooring/paint; CapEx separate"),
    ("full_gut", 50, "Heavy interior reno; CapEx still listed as add-on (not double-count silently)"),
)
CONTINGENCY = 0.10  # Offer terms (ARV %, fee, contingency) come from resources/price_book.json.

# Generic mid baselines (labor+materials). Interior matrix does NOT include these.
# Roof scales lightly with GLA; others are lump midpoints from the default price book.
CAPEX_BASELINES: dict[str, dict[str, Any]] = {
    "roof": {
        "label": "Roof",
        "mid": 15_000,
        "range": (12_000, 18_000),
        "per_sqft": 11.0,  # ~$11/sqft living as rough mid when GLA known
        "unit": "EA",
        "note": "Asphalt tear-off mid. Prefer GLA×$11 when sizing; clamp to range.",
    },
    "hvac": {
        "label": "HVAC (furnace + A/C)",
        "mid": 8_000,
        "range": (6_500, 9_500),
        "unit": "EA",
        "note": "Full system mid unless age ≤5 confirmed.",
    },
    "water_heater": {
        "label": "Water heater",
        "mid": 1_600,
        "range": (1_200, 2_000),
        "unit": "EA",
        "note": "Standard tank mid.",
    },
    "plumbing": {
        "label": "Plumbing (repipe risk)",
        "mid": 9_000,
        "range": (6_000, 12_000),
        "unit": "EA",
        "note": "Only if galvanized/PB / pre-1985 evidence; else inspection contingency.",
    },
    "electrical": {
        "label": "Electrical panel",
        "mid": 3_250,
        "range": (2_500, 4_000),
        "unit": "EA",
        "note": "Panel upgrade mid; full rewire is separate / full_gut territory.",
    },
    "junk": {
        "label": "Junk / debris removal",
        "mid": 2_500,
        "range": (1_500, 5_000),
        "unit": "EA",
        "note": "From Default Build Junk Removal Needed?",
    },
}

CAPEX_KEYS = ("roof", "hvac", "water_heater", "plumbing", "electrical", "junk")

# Default Build custom field name → capex key + kind
_FIELD_MAP = {
    "roof condition": ("roof", "condition"),
    "roof age (years)": ("roof", "age"),
    "roof notes": ("roof", "notes"),
    "hvac condition": ("hvac", "condition"),
    "hvac age (years)": ("hvac", "age"),
    "hvac notes": ("hvac", "notes"),
    "water heater condition": ("water_heater", "condition"),
    "water heater age (years)": ("water_heater", "age"),
    "water heater notes": ("water_heater", "notes"),
    "plumbing condition": ("plumbing", "condition"),
    "plumbing type": ("plumbing", "type"),
    "plumbing notes": ("plumbing", "notes"),
    "electrical condition": ("electrical", "condition"),
    "panel type": ("electrical", "type"),
    "electrical notes": ("electrical", "notes"),
    "junk / debris present?": ("junk", "condition"),
    "junk removal needed?": ("junk", "condition"),
    "junk removal notes": ("junk", "notes"),
    "overall condition": ("_general", "overall"),
    "interior condition notes": ("_general", "interior"),
    "exterior condition notes": ("_general", "exterior"),
    "soft floors / water damage?": ("_general", "soft_floors"),
    "prior flooding or mold?": ("_general", "flood_mold"),
    "year of last major update": ("_general", "last_update"),
    "vacancy status": ("_general", "vacancy"),
}

_NOTE_HINTS = (
    (r"\broof\b.*(bad|leak|replace|fail|gone|needs)", "roof", "needs_replacement"),
    (r"\broof\b.*(new|recent|good|insur)", "roof", "good"),
    (r"\bhvac\b.*(bad|replace|dead|broken|needs)", "hvac", "needs_replacement"),
    (r"\b(a/?c|air\s*condition)\b.*(bad|replace|dead|needs)", "hvac", "needs_replacement"),
    (r"\bhvac\b.*(new|recent|good)", "hvac", "good"),
    (r"\bwater\s*heater\b.*(bad|replace|leaking|needs)", "water_heater", "needs_replacement"),
    (r"\bwater\s*heater\b.*(new|recent|good)", "water_heater", "good"),
    (r"\b(plumb|repipe|galvanized|polybutylene)\b.*(bad|replace|needs)", "plumbing", "needs_replacement"),
    (r"\b(fuse\s*box|knob\s*&\s*tube|panel\s*upgrade|rewire|re-wire)\b", "electrical", "needs_replacement"),
    (r"\b(junk|debris|hoard|trashed)\b", "junk", "needs_replacement"),
)

# Site / condition flags beyond the five CapEx systems (notes + fields + map).
_EXTRA_HINTS = (
    (r"\bpool\b", "pool"),
    (r"\b(fence|fencing)\b", "fence"),
    (r"\b(rewire|re-wire|knob\s*&\s*tube|aluminum\s*wiring)\b", "rewire"),
    (r"\b(flood|flooding|water\s*damage|water\s*intrusion|mold|soft\s*floor|subfloor)\b", "water_damage"),
)

SITE_EXTRAS: dict[str, dict[str, Any]] = {
    "pool": {
        "label": "Pool (resurfacing / equipment risk)",
        "mid": 8_500,
        "range": (4_000, 25_000),
        "note": "Has pool mentioned — resurface/equipment mid. New pool is out of scope.",
    },
    "fence": {
        "label": "Fence repair / replace",
        "mid": 3_500,
        "range": (1_500, 8_000),
        "note": "Fence mentioned — typical privacy stretch mid.",
    },
    "rewire": {
        "label": "Full rewire risk",
        "mid": 12_000,
        "range": (7_000, 20_000),
        "note": "Rewire / knob&tube language — on top of panel upgrade.",
    },
    "water_damage": {
        "label": "Water damage / flood / mold contingency",
        "mid": 7_500,
        "range": (2_500, 25_000),
        "note": "Flood/mold/soft floors noted — inspection contingency, not a fixed bid.",
    },
}

# Mid $ from references/custom-costs.md — custom SOW is additive to the matrix.
CUSTOM_COSTS: dict[str, dict[str, Any]] = {
    "lvp": {"label": "LVP / LVT flooring", "unit": "SF", "mid": 3.50, "waste": 0.10},
    "carpet": {"label": "Carpet", "unit": "SF", "mid": 3.00, "waste": 0.0},
    "tile": {"label": "Tile", "unit": "SF", "mid": 12.00, "waste": 0.10},
    "paint": {"label": "Interior paint (all-in)", "unit": "SF wall", "mid": 3.00, "waste": 0.0},
    "primer": {"label": "Primer", "unit": "SF wall", "mid": 2.00, "waste": 0.0},
    "drywall_sf": {"label": "Drywall (new)", "unit": "SF", "mid": 5.00, "waste": 0.0},
    "drywall_punch": {"label": "Drywall punch", "unit": "EA", "mid": 250.0, "waste": 0.0},
    "kitchen_cabinets_lg": {"label": "Kitchen cabinets (larger)", "unit": "EA", "mid": 3900.0, "waste": 0.0},
    "kitchen_cabinets_sm": {"label": "Kitchen cabinets (smaller)", "unit": "EA", "mid": 2900.0, "waste": 0.0},
    "countertop": {"label": "Countertop (lump)", "unit": "EA", "mid": 2500.0, "waste": 0.0},
    "kitchen_fixtures": {"label": "Kitchen fixtures allowance", "unit": "EA", "mid": 650.0, "waste": 0.0},
    "bath_full": {"label": "Full bath renovation", "unit": "EA", "mid": 4000.0, "waste": 0.0},
    "bath_half": {"label": "Half bath refresh", "unit": "EA", "mid": 1800.0, "waste": 0.0},
    "light_fixtures": {"label": "Light fixtures (whole house)", "unit": "EA", "mid": 1000.0, "waste": 0.0},
    "outlets_switches": {"label": "Outlets / switches (whole house)", "unit": "EA", "mid": 400.0, "waste": 0.0},
    "door_interior": {"label": "Interior door slab", "unit": "EA", "mid": 220.0, "waste": 0.0},
    "door_exterior": {"label": "Exterior door", "unit": "EA", "mid": 700.0, "waste": 0.0},
    "trim_misc": {"label": "Misc trim / shoe mold", "unit": "EA", "mid": 500.0, "waste": 0.0},
    "window": {"label": "Vinyl window replace", "unit": "EA", "mid": 550.0, "waste": 0.0},
    "appliances_ss": {"label": "Appliance package (SS)", "unit": "EA", "mid": 2950.0, "waste": 0.0},
    "appliances_wb": {"label": "Appliance package (W/B)", "unit": "EA", "mid": 1800.0, "waste": 0.0},
    "cleanup_light": {"label": "General cleanup", "unit": "EA", "mid": 1000.0, "waste": 0.0},
    "demo_moderate": {"label": "Targeted demo + 1 dumpster", "unit": "EA", "mid": 2500.0, "waste": 0.0},
    "demo_full": {"label": "Gut demo + 2 dumpsters", "unit": "EA", "mid": 4500.0, "waste": 0.0},
    "power_wash": {"label": "Power wash", "unit": "EA", "mid": 350.0, "waste": 0.0},
    "soffit_patch": {"label": "Soffit patch", "unit": "EA", "mid": 100.0, "waste": 0.0},
    "fascia_patch": {"label": "Fascia patch", "unit": "EA", "mid": 100.0, "waste": 0.0},
    "gutter_repair": {"label": "Gutter repair", "unit": "EA", "mid": 125.0, "waste": 0.0},
    "fence_lf": {"label": "Fence wood 6ft (new)", "unit": "LF", "mid": 28.0, "waste": 0.0},
    "fence_repair_lf": {"label": "Fence repair", "unit": "LF", "mid": 12.0, "waste": 0.0},
    "pool_resurface": {"label": "Pool resurface / equipment", "unit": "EA", "mid": 8500.0, "waste": 0.0},
    "landscaping_basic": {"label": "Basic landscaping / curb", "unit": "EA", "mid": 800.0, "waste": 0.0},
}

_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif", ".tif", ".tiff", ".bmp")
_DIM_KEYS = (
    "gla",
    "kitchen_sf",
    "bath_full",
    "bath_half",
    "lvp_sf",
    "carpet_sf",
    "tile_sf",
    "paint_wall_sf",
    "windows_replace",
    "doors_interior",
    "doors_exterior",
    "fence_lf",
    "drywall_sf",
    "drywall_punch",
    "soffit_patch",
    "fascia_patch",
    "gutter_repair",
)


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def _int(v: Any) -> int | None:
    n = _num(v)
    return int(n) if n is not None else None


def _pick_map_id(find: dict | None) -> int | None:
    if not find:
        return None
    for row in find.get("properties") or []:
        pid = row.get("id") or row.get("dataflik_id") or row.get("property_id")
        n = _int(pid)
        if n:
            return n
    return None


def _subject_from_detail(detail: dict) -> dict:
    beds = detail.get("bedrooms") or detail.get("beds")
    baths = detail.get("bathrooms") or detail.get("baths")
    gla = (
        detail.get("living_square_feet")
        or detail.get("size")
        or detail.get("building_square_feet")
        or detail.get("sqft")
    )
    return {
        "gla": _int(gla),
        "beds": _num(beds),
        "baths": _num(baths),
        "year_built": _int(detail.get("years_built") or detail.get("year_built")),
        "property_type": detail.get("property_type") or detail.get("type"),
        "address": detail.get("address") or detail.get("formatted_address"),
        "city": detail.get("city"),
        "state": (detail.get("state") or "").upper() or None,
        "zip": detail.get("zip") or detail.get("zip_code"),
        "county": detail.get("county") or detail.get("county_name"),
        "estimated_value": _num(
            detail.get("estimatedValue")
            or detail.get("estimated_value")
            or detail.get("avm")
            or detail.get("value")
        ),
    }


def _truthy_flag(v: Any) -> bool:
    if v is True or v == 1:
        return True
    s = str(v or "").strip().lower()
    return s in ("1", "true", "yes", "y", "present")


def _scan_map_for_extras(blob: dict | None, extras: dict[str, bool], hits: list[str]) -> None:
    """Pull pool/fence-ish signals from SiftMap find/detail payloads."""
    if not isinstance(blob, dict):
        return
    # Direct boolean / presence fields common on map payloads.
    pool_keys = (
        "hasPool", "has_pool", "pool", "swimmingPool", "swimming_pool", "poolPresent",
    )
    fence_keys = ("hasFence", "has_fence", "fence", "fencing")
    for k in pool_keys:
        if k in blob and _truthy_flag(blob.get(k)):
            extras["pool"] = True
            hits.append(f"pool: map.{k}={blob.get(k)}")
    for k in fence_keys:
        if k in blob and _truthy_flag(blob.get(k)):
            extras["fence"] = True
            hits.append(f"fence: map.{k}={blob.get(k)}")
    # Flatten a few stringy fields into the text scanner.
    for k in ("features", "amenities", "propertyFeatures", "remarks", "description"):
        val = blob.get(k)
        if isinstance(val, list):
            val = " ".join(str(x) for x in val)
        if val:
            _scan_text_for_extras(f"map.{k}: {val}", extras, hits)


def _parse_condition(raw: Any) -> str | None:
    """Map a Default Build dropdown (or a typed note) onto good / needs / unknown.

    Live options are not the words "good" and "bad":
    Insurable, Working, No Known Issues, Recently Replaced, No,
    Needs Replacement, Known Issues, Yes - minor / significant.
    """
    s = str(raw or "").strip().lower()
    if not s:
        return None
    if s in ("unknown", "unsure", "n/a", "na", "?") or s.startswith("unknown"):
        return "unknown"
    # Good labels first so "no known issues" and "recently replaced" stay good.
    if (
        s in ("no", "none", "working", "insurable", "good")
        or s.startswith("no ")
        or "no known" in s
        or "insur" in s
        or "recent" in s
        or s.startswith("excellent")
        or "minor cosmetics" in s
        or re.search(r"\b(good|ok|fine|working)\b", s)
    ):
        return "good"
    if (
        s.startswith("yes")
        or "needs" in s
        or "known issues" in s
        or "replacement" in s
        or re.search(r"\b(fail|poor|bad|distressed|major)\b", s)
    ):
        return "needs_replacement"
    if "unknown" in s or "unsure" in s or s == "suspected":
        return "unknown"
    return None


def _age_to_status(key: str, age: float | None) -> str | None:
    if age is None:
        return None
    # Years that usually force replacement / high risk if not confirmed new work.
    limits = {"roof": 15, "hvac": 15, "water_heater": 10, "plumbing": 40, "electrical": 40}
    lim = limits.get(key)
    if lim is None:
        return None
    if age >= lim:
        return "needs_replacement"
    if age <= 5:
        return "good"
    return None


def _normalize_capex(raw: Any) -> dict[str, str]:
    out = {k: "unknown" for k in CAPEX_KEYS}
    if not isinstance(raw, dict):
        return out
    aliases = {
        "water heater": "water_heater",
        "waterheater": "water_heater",
        "ac": "hvac",
        "hvac": "hvac",
        "roof": "roof",
        "plumbing": "plumbing",
        "electrical": "electrical",
        "electric": "electrical",
        "junk": "junk",
        "debris": "junk",
    }
    for k, v in raw.items():
        key = aliases.get(str(k).strip().lower().replace("-", "_"), str(k).strip().lower().replace("-", "_"))
        if key not in out:
            continue
        parsed = _parse_condition(v)
        if parsed:
            out[key] = parsed
        elif str(v).strip().lower() in ("good", "needs_replacement", "unknown"):
            out[key] = str(v).strip().lower()
    return out


def _merge_status(cur: str, nxt: str | None) -> str:
    if not nxt:
        return cur
    rank = {"good": 0, "unknown": 1, "needs_replacement": 2}
    return nxt if rank.get(nxt, 1) >= rank.get(cur, 1) else cur


def _scan_text_for_extras(text: str, extras: dict[str, bool], hits: list[str]) -> None:
    for pat, key in _EXTRA_HINTS:
        if re.search(pat, text, re.I):
            extras[key] = True
            hits.append(f"{key}: {text[:140]}")


def _parse_room_sf(text: str, label: str) -> float | None:
    """kitchen 12x10 / kitchen 120 sf → SF."""
    m = re.search(
        rf"\b{label}\b[^\d]{{0,12}}(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)",
        text,
        re.I,
    )
    if m:
        return round(float(m.group(1)) * float(m.group(2)), 1)
    m = re.search(
        rf"\b{label}\b[^\d]{{0,12}}(\d+(?:\.\d+)?)\s*(?:sf|sq\.?\s*ft|sqft)\b",
        text,
        re.I,
    )
    if m:
        return float(m.group(1))
    m = re.search(
        rf"(\d+(?:\.\d+)?)\s*(?:sf|sq\.?\s*ft|sqft)\b[^\n]{{0,20}}\b{label}\b",
        text,
        re.I,
    )
    if m:
        return float(m.group(1))
    return None


def _dimensions_from_text(text: str) -> dict[str, Any]:
    """Pull dimension hints from board notes / chat paste."""
    if not text or not str(text).strip():
        return {}
    out: dict[str, Any] = {}
    t = str(text)

    kitchen = _parse_room_sf(t, "kitchen")
    if kitchen:
        out["kitchen_sf"] = kitchen

    for key, pat in (
        ("lvp_sf", r"\blvp\b[^\d]{0,8}(\d+(?:\.\d+)?)"),
        ("carpet_sf", r"\bcarpet\b[^\d]{0,8}(\d+(?:\.\d+)?)"),
        ("tile_sf", r"\btile\b[^\d]{0,8}(\d+(?:\.\d+)?)"),
        ("paint_wall_sf", r"\bpaint(?:able)?\b[^\d]{0,12}(\d+(?:\.\d+)?)"),
        ("fence_lf", r"\bfence\b[^\d]{0,12}(\d+(?:\.\d+)?)\s*(?:lf|lin)"),
        ("gla", r"\b(?:gla|living)\b[^\d]{0,8}(\d{3,5})"),
    ):
        m = re.search(pat, t, re.I)
        if m:
            out[key] = float(m.group(1))

    m = re.search(r"\b(\d+)\s*full\s*baths?\b", t, re.I)
    if m:
        out["bath_full"] = int(m.group(1))
    m = re.search(r"\b(\d+)\s*half\s*baths?\b", t, re.I)
    if m:
        out["bath_half"] = int(m.group(1))
    m = re.search(r"\breplace\s+(\d+)\s+windows?\b", t, re.I) or re.search(
        r"\b(\d+)\s+windows?\s+(?:to\s+)?replace\b", t, re.I
    )
    if m:
        out["windows_replace"] = int(m.group(1))
    m = re.search(r"\b(\d+)\s+interior\s+doors?\b", t, re.I)
    if m:
        out["doors_interior"] = int(m.group(1))

    if re.search(r"\bgalley\b|\bsmall\s+kitchen\b", t, re.I):
        out["kitchen_size"] = "sm"
    elif re.search(r"\blarge\s+kitchen\b|\beat-?in\s+kitchen\b", t, re.I):
        out["kitchen_size"] = "lg"

    if re.search(r"\bfull\s+gut\b|\bgut\s+demo\b|\bhoard", t, re.I):
        out["demo"] = "full"
    elif re.search(r"\btargeted\s+demo\b|\bmoderate\s+demo\b|\btear[- ]out\b", t, re.I):
        out["demo"] = "moderate"
    elif re.search(r"\blight\s+cleanup\b|\bcosmetic\b", t, re.I):
        out["demo"] = "light"

    if re.search(r"\bstainless\b|\bss\s+appliances?\b", t, re.I):
        out["appliances"] = "ss"
    elif re.search(r"\bappliance\s+package\b", t, re.I):
        out["appliances"] = "wb"

    if out:
        out["source"] = "notes"
    return out


def _merge_dimensions(*parts: dict | None) -> dict[str, Any]:
    """Later parts win on set keys; track source mix."""
    merged: dict[str, Any] = {}
    sources: list[str] = []
    for part in parts:
        if not isinstance(part, dict) or not part:
            continue
        src = str(part.get("source") or "").strip()
        if src:
            sources.append(src)
        for k, v in part.items():
            if k == "source":
                continue
            if v is None or v == "":
                continue
            merged[k] = v
    if not merged:
        return {}
    uniq = list(dict.fromkeys(sources))
    merged["source"] = "mixed" if len(uniq) > 1 else (uniq[0] if uniq else "operator")
    return merged


def _normalize_dimensions(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for k in _DIM_KEYS:
        if k in raw and raw[k] is not None and str(raw[k]).strip() != "":
            n = _num(raw[k])
            if n is not None:
                out[k] = int(n) if k.startswith(("bath_", "windows_", "doors_", "drywall_punch", "soffit", "fascia", "gutter")) else n
    for k in ("kitchen_size", "demo", "appliances", "source"):
        if raw.get(k):
            out[k] = str(raw[k]).strip().lower()
    # Pass through explicit line qty overrides: {"lines": {"window": 4, ...}}
    lines = raw.get("lines")
    if isinstance(lines, dict):
        cleaned = {}
        for lk, lv in lines.items():
            n = _num(lv)
            if n is not None and str(lk) in CUSTOM_COSTS:
                cleaned[str(lk)] = n
        if cleaned:
            out["lines"] = cleaned
    return out


def _line(key: str, qty: float, *, note: str = "", book: dict | None = None) -> dict[str, Any] | None:
    spec = CUSTOM_COSTS.get(key)
    if not spec or qty is None or qty <= 0:
        return None
    waste = float(spec.get("waste") or 0)
    bill_qty = qty * (1 + waste)
    saved, source = _pb().custom_price(book, key)
    unit_cost = float(spec["mid"]) if saved is None else saved
    total = round(bill_qty * unit_cost, 2)
    return {
        "key": key,
        "label": spec["label"],
        "unit": spec["unit"],
        "qty": round(qty, 2),
        "bill_qty": round(bill_qty, 2),
        "unit_cost": round(unit_cost, 4),
        "price_source": source,
        "total": total,
        "note": note,
    }


def _custom_sow(
    dims: dict[str, Any],
    *,
    gla: int | None,
    extras: dict[str, bool] | None = None,
    baths_subject: float | None = None,
    contingency_pct: float = CONTINGENCY,
    book: dict | None = None,
) -> dict[str, Any] | None:
    """Build cheat-sheet custom SOW from dimensions / photo-derived qty. Additive to matrix."""
    if not dims and not (extras and any((extras or {}).values())):
        return None

    lines: list[dict[str, Any]] = []
    extras = extras or {}

    def add(key: str, qty: float, note: str = "") -> None:
        row = _line(key, qty, note=note, book=book)
        if row:
            lines.append(row)

    # Explicit line overrides from agent/operator first.
    for lk, lv in (dims.get("lines") or {}).items():
        add(str(lk), float(lv), note="operator/photo line")

    kitchen_size = str(dims.get("kitchen_size") or "lg")
    if dims.get("kitchen_sf") or dims.get("kitchen_size") or dims.get("lines"):
        pass
    # Kitchen package when any kitchen signal or custom mode with baths/flooring
    kitchen_signal = any(k in dims for k in ("kitchen_sf", "kitchen_size")) or bool(dims.get("do_kitchen"))
    bath_full = _int(dims.get("bath_full"))
    bath_half = _int(dims.get("bath_half"))
    if bath_full is None and baths_subject and baths_subject >= 1 and dims.get("source") in (
        "photo_estimate",
        "operator",
        "mixed",
        "notes",
    ):
        # Only auto-fill baths when we already have other custom signals.
        if any(k in dims for k in ("lvp_sf", "carpet_sf", "tile_sf", "kitchen_sf", "kitchen_size", "do_kitchen")):
            bath_full = int(baths_subject) if float(baths_subject) == int(baths_subject) else int(baths_subject)
            bath_half = 1 if float(baths_subject) % 1 else 0

    flooring = any(k in dims for k in ("lvp_sf", "carpet_sf", "tile_sf"))
    paint_sf = _num(dims.get("paint_wall_sf"))
    if paint_sf is None and gla and (flooring or kitchen_signal or bath_full or dims.get("do_paint")):
        paint_sf = round(gla * 3.5, 1)

    if kitchen_signal or dims.get("do_kitchen"):
        cab = "kitchen_cabinets_sm" if kitchen_size == "sm" else "kitchen_cabinets_lg"
        if cab not in (dims.get("lines") or {}):
            add(cab, 1, note=f"kitchen_size={kitchen_size}")
        if "countertop" not in (dims.get("lines") or {}):
            add("countertop", 1)
        if "kitchen_fixtures" not in (dims.get("lines") or {}):
            add("kitchen_fixtures", 1)

    if bath_full:
        add("bath_full", bath_full)
    if bath_half:
        add("bath_half", bath_half)

    for floor_key, dim_key in (("lvp", "lvp_sf"), ("carpet", "carpet_sf"), ("tile", "tile_sf")):
        q = _num(dims.get(dim_key))
        if q:
            add(floor_key, q)

    if paint_sf:
        add("paint", paint_sf, note="walls ≈ GLA×3.5" if dims.get("paint_wall_sf") is None else "")
        if dims.get("primer"):
            add("primer", paint_sf * 0.5)

    q = _num(dims.get("drywall_sf"))
    if q:
        add("drywall_sf", q)
    q = _num(dims.get("drywall_punch"))
    if q:
        add("drywall_punch", q)

    q = _num(dims.get("windows_replace"))
    if q:
        add("window", q, note="count from photos — round down")
    q = _num(dims.get("doors_interior"))
    if q:
        add("door_interior", q)
    q = _num(dims.get("doors_exterior"))
    if q:
        add("door_exterior", q)

    # Whole-house lumps when we have a real interior scope started
    if lines and not dims.get("skip_lumps"):
        have = {x["key"] for x in lines}
        if "light_fixtures" not in have and (flooring or kitchen_signal or bath_full):
            add("light_fixtures", 1)
        if "outlets_switches" not in have and (flooring or kitchen_signal or bath_full):
            add("outlets_switches", 1)
        if "trim_misc" not in have and flooring:
            add("trim_misc", 1)

    demo = str(dims.get("demo") or "").lower()
    if demo == "full":
        add("demo_full", 1)
    elif demo == "moderate":
        add("demo_moderate", 1)
    elif demo == "light" or (lines and not demo):
        if demo == "light":
            add("cleanup_light", 1)

    apps = str(dims.get("appliances") or "").lower()
    if apps == "ss":
        add("appliances_ss", 1)
    elif apps == "wb":
        add("appliances_wb", 1)

    # Exterior / site from dims + extras flags (avoid double-count with SITE_EXTRAS $ if we itemize)
    fence_lf = _num(dims.get("fence_lf"))
    if fence_lf:
        repair = bool(dims.get("fence_repair")) or extras.get("fence")
        add("fence_repair_lf" if repair else "fence_lf", fence_lf)
    elif extras.get("fence") and "fence_lf" not in (dims.get("lines") or {}):
        add("fence_repair_lf", 40, note="fence flagged — default 40 LF repair until measured")

    if extras.get("pool") or dims.get("do_pool"):
        add("pool_resurface", 1)
    if dims.get("do_power_wash"):
        add("power_wash", 1)
    if dims.get("do_landscaping"):
        add("landscaping_basic", 1)
    for k in ("soffit_patch", "fascia_patch", "gutter_repair"):
        q = _num(dims.get(k))
        if q:
            add(k, q)

    # Dedupe keys: keep first
    seen: set[str] = set()
    uniq_lines: list[dict] = []
    for row in lines:
        if row["key"] in seen:
            continue
        seen.add(row["key"])
        uniq_lines.append(row)

    if not uniq_lines:
        return None

    subtotal = round(sum(r["total"] for r in uniq_lines), 2)
    contingency = round(subtotal * contingency_pct, 2)
    buffered = round(subtotal + contingency, 2)
    return {
        "pricing": "your saved prices where set, otherwise references/custom-costs.md (cheat sheet mid)",
        "dimensions": {k: v for k, v in dims.items() if k != "lines"},
        "lines": uniq_lines,
        "subtotal": subtotal,
        "contingency_pct": contingency_pct,
        "contingency": contingency,
        "buffered": buffered,
        "alongside_matrix": True,
        "note": (
            "Custom SOW from dimensions / photo qty — additive to lipstick/medium/full_gut. "
            "CapEx baselines stay separate. Not a contractor bid."
        ),
    }


def _list_record_photos(account: Account, crm_uuid: str) -> dict[str, Any]:
    """Documents tab — flag image-like files the agent can open via datasift_account."""
    try:
        docs = account.record_documents(str(crm_uuid), limit=50) or []
    except (CRMError, DataSiftAuthError) as e:
        return {"ok": False, "error": str(e), "photos": [], "other": []}

    photos: list[dict] = []
    other: list[dict] = []
    for d in docs:
        if not isinstance(d, dict):
            continue
        name = str(d.get("filename") or d.get("name") or "")
        ext = str(d.get("extension") or Path(name).suffix.lstrip(".") or "").lower()
        if not ext and "." in name:
            ext = name.rsplit(".", 1)[-1].lower()
        row = {
            "filename": name,
            "extension": ext,
            "size": d.get("size"),
            "uuid": d.get("uuid") or d.get("id"),
            "url": d.get("url") or d.get("file") or d.get("download_url"),
        }
        if f".{ext}" in _IMG_EXT or ext in {e.lstrip(".") for e in _IMG_EXT}:
            photos.append(row)
        else:
            other.append(row)
    return {
        "ok": True,
        "photos": photos,
        "other": other,
        "photo_count": len(photos),
        "hint": (
            "Photos on the DataSift Documents tab. Agent should review interior/exterior, "
            "derive dimensions/scope, re-call rehab_estimator with dimensions + photo_notes. "
            "Or pass a Dropbox share link (dropbox_url) — optional."
        ),
    }


def _capex_from_crm(
    account: Account, crm_uuid: str
) -> tuple[dict[str, str], dict[str, Any], list[str], dict[str, bool]]:
    """Read Default Build CapEx + condition fields and recent notes."""
    statuses = {k: "unknown" for k in CAPEX_KEYS}
    extras = {k: False for k in SITE_EXTRAS}
    evidence: dict[str, Any] = {"fields": {}, "notes_hits": [], "general": {}, "extra_hits": []}
    sources: list[str] = []

    try:
        fields = account.record_fields(crm_uuid)
    except (CRMError, DataSiftAuthError) as e:
        return statuses, evidence, [f"custom fields skipped: {e}"], extras

    for item in fields or []:
        cf = item.get("custom_field") or {}
        name = (cf.get("name") or cf.get("label") or "").strip()
        mapped = _FIELD_MAP.get(name.lower())
        if not mapped:
            # Still scan free-text field values for pool/fence/rewire/flood.
            val_any = account.label_field(item)
            if val_any:
                _scan_text_for_extras(f"{name}: {val_any}", extras, evidence["extra_hits"])
            continue
        key, kind = mapped
        val = account.label_field(item)
        if val is None or str(val).strip() == "":
            continue
        evidence["fields"][name] = val
        _scan_text_for_extras(f"{name}: {val}", extras, evidence["extra_hits"])
        if key == "_general":
            evidence["general"][kind] = val
            continue
        if kind == "condition":
            statuses[key] = _merge_status(statuses[key], _parse_condition(val))
        elif kind == "age":
            statuses[key] = _merge_status(statuses[key], _age_to_status(key, _num(val)))
        elif kind == "type":
            low = str(val).lower()
            if key == "plumbing" and any(w in low for w in ("galvanized", "polybutylene", "pb", "poly")):
                statuses[key] = _merge_status(statuses[key], "needs_replacement")
            if key == "electrical" and any(w in low for w in ("fuse", "knob", "60 amp", "100 amp")):
                statuses[key] = _merge_status(statuses[key], "needs_replacement")
                if "knob" in low or "rewire" in low:
                    extras["rewire"] = True
        elif kind == "notes":
            for pat, ckey, st in _NOTE_HINTS:
                if ckey == key and re.search(pat, str(val), re.I):
                    statuses[key] = _merge_status(statuses[key], st)

    if evidence["fields"]:
        sources.append("custom_fields")

    # Dollars come from the Default Build dropdowns. Message-board text does not
    # flip a system to "needs replacement" or add a pool/fence line.
    return statuses, evidence, sources, extras


_SCOPE_GUT = re.compile(r"\b(full gut|gut rehab|down to the studs|studs|stripped|uninhabitable)\b", re.I)
_SCOPE_MEDIUM = re.compile(r"\b(kitchen|bath|cabinet|countertop|new floors|flooring)\b", re.I)
_SCOPE_LIPSTICK = re.compile(
    r"\b(paint|deep clean|cleaning|fixture|hardware|pressure wash|landscap|cosmetic|decent)\b",
    re.I,
)

# Dropdown → add dollars on every row, or leave them off. Unknown and blank add nothing.
# The three rehab prices are interior only. A working system is in none of them.
_ADD_VALUES = {
    "roof": {"needs replacement"},
    "hvac": {"needs replacement"},
    "water_heater": {"needs replacement"},
    "plumbing": {"needs full replacement"},
    "electrical": {"needs panel upgrade"},
}
_LEAVE_VALUES = {
    "roof": {"insurable", "recently replaced"},
    "hvac": {"working", "insurable"},
    "water_heater": {"working", "recently replaced"},
    "plumbing": {"no known issues", "known issues"},
    "electrical": {"no known issues", "known issues"},
}
_SYSTEM_FIELDS = (
    ("roof", "Roof", "Roof Condition"),
    ("hvac", "HVAC", "HVAC Condition"),
    ("water_heater", "Water heater", "Water Heater Condition"),
    ("plumbing", "Plumbing", "Plumbing Condition"),
    ("electrical", "Electrical", "Electrical Condition"),
)
_AGE_FIELDS = (
    ("roof", "Roof Age (Years)", 15),
    ("hvac", "HVAC Age (Years)", 15),
    ("water_heater", "Water Heater Age (Years)", 10),
)


def _scope_from_notes(text: str) -> str | None:
    """Interior/exterior notes name the interior scope. Blank CapEx does not."""
    if not (text or "").strip():
        return None
    if _SCOPE_GUT.search(text):
        return "full_gut"
    if _SCOPE_MEDIUM.search(text):
        return "medium"
    if _SCOPE_LIPSTICK.search(text):
        return "lipstick"
    return None


def _field(fields: dict, name: str) -> str:
    for key, val in (fields or {}).items():
        if str(key).strip().lower() == name.lower() and str(val).strip():
            return str(val).strip()
    return ""


def _blank_value(val: str) -> bool:
    return not val or val.strip().lower() in {"unknown", "unsure", "n/a", "na", "?"}


def _junk_dollars(val: str) -> int | None:
    s = val.strip().lower()
    if not s or _blank_value(s):
        return None
    if s == "no" or s.startswith("no ") or s.startswith("no-"):
        return 0
    if "minor" in s:
        return 1_500
    if s.startswith("yes") or "significant" in s:
        return 4_000
    return None


def _rehab_plan(fields: dict, gla: int | None, *, book: dict | None = None,
                marked: dict[str, str] | None = None) -> dict[str, Any]:
    """What the Default Build dropdowns add, and what they leave off.

    No detail → medium. Unknown CapEx adds $0 and does not pick a gut.
    System dollars are not inside the three interior prices. They are added
    to every row only when a dropdown, or `marked` for this run, says replace.
    `marked` is what was passed in for this estimate. It wins over the record.
    """
    marked = {k: v for k, v in (marked or {}).items() if v in ("good", "needs_replacement")}
    added: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    blank: list[str] = []
    added_keys: set[str] = set()

    def add(key: str, label: str, value: str, dollars: int) -> None:
        if key in added_keys or marked.get(key) == "good":
            return
        added_keys.add(key)
        if label in blank:
            blank.remove(label)
        added.append({"key": key, "label": label, "value": value, "dollars": int(dollars)})

    def leave(key: str, label: str, value: str) -> None:
        if key in added_keys or any(r["key"] == key for r in left):
            return
        left.append({"key": key, "label": label, "value": value})

    def cost(key: str) -> int:
        return _capex_dollars(key, gla, book)

    names = {**{key: label for key, label, _ in _SYSTEM_FIELDS}, "junk": "Junk"}
    for key, status in marked.items():
        if status == "good":
            leave(key, names[key], "marked good")
        else:
            add(key, names[key], "marked for replacement", cost(key))

    for key, label, fname in _SYSTEM_FIELDS:
        raw = _field(fields, fname)
        low = raw.lower()
        if _blank_value(raw):
            age_name, limit = next((n, lim) for k, n, lim in _AGE_FIELDS if k == key) if key in {k for k, _, _ in _AGE_FIELDS} else (None, None)
            age = _num(_field(fields, age_name)) if age_name else None
            if age is not None and limit is not None and age >= limit:
                add(key, label, f"{int(age)} years", cost(key))
            else:
                blank.append(label)
            continue
        if low in _ADD_VALUES[key]:
            add(key, label, raw, cost(key))
        else:
            leave(key, label, raw)

    plumbing_type = _field(fields, "Plumbing Type")
    if plumbing_type and not _blank_value(plumbing_type):
        low = plumbing_type.lower()
        if any(w in low for w in ("galvanized", "polybutylene", "poly")):
            add("plumbing", "Plumbing", plumbing_type, cost("plumbing"))
        elif "plumbing" not in added_keys and not any(r["key"] == "plumbing" for r in left):
            leave("plumbing", "Plumbing", plumbing_type)
    panel = _field(fields, "Panel Type")
    if panel and not _blank_value(panel):
        low = panel.lower()
        if any(w in low for w in ("fuse", "knob")):
            add("electrical", "Electrical", panel, cost("electrical"))
        elif "electrical" not in added_keys and not any(r["key"] == "electrical" for r in left):
            leave("electrical", "Electrical", panel)

    junk_vals = [
        _field(fields, "Junk Removal Needed?"),
        _field(fields, "Junk / Debris Present?"),
    ]
    junk_choice: tuple[int, str] | None = None
    saw_junk = False
    for raw in junk_vals:
        if not raw:
            continue
        saw_junk = True
        dollars = _junk_dollars(raw)
        if dollars is None:
            continue
        if junk_choice is None or dollars > junk_choice[0]:
            junk_choice = (dollars, raw)
    if junk_choice is None:
        if not saw_junk:
            blank.append("Junk")
    elif junk_choice[0] > 0:
        saved = _pb().lump_price(book, _pb().CAPEX_PRICES["junk"], gla)[0]
        add("junk", "Junk", junk_choice[1], junk_choice[0] if saved is None else saved)
    else:
        leave("junk", "Junk", junk_choice[1])

    soft = _field(fields, "Soft Floors / Water Damage?")
    if soft and not _blank_value(soft):
        if soft.lower().startswith("yes"):
            add("soft_floors", "Soft floors", soft, 2_500)
        elif soft.lower().startswith("suspected"):
            leave("soft_floors", "Soft floors", soft)
    flood = _field(fields, "Prior Flooding or Mold?")
    if flood and not _blank_value(flood) and flood.lower().startswith("yes"):
        add("flood", "Flood / mold", flood, 5_000)

    interior = _field(fields, "Interior Condition Notes")
    exterior = _field(fields, "Exterior Condition Notes")
    overall = _field(fields, "Overall Condition")
    text = f"{interior} {exterior}"
    if _SCOPE_GUT.search(text):
        scenario, why = "full_gut", "Condition notes describe a gut. Drywall comes out."
    elif overall.lower().startswith(("poor", "distressed")):
        scenario, why = "full_gut", f"Overall condition: {overall}."
    elif _SCOPE_MEDIUM.search(text):
        scenario, why = "medium", "Condition notes are a refresh, not a gut."
    elif overall.lower().startswith("fair"):
        scenario, why = "medium", f"Overall condition: {overall}."
    elif overall.lower().startswith(("excellent", "good")):
        scenario, why = "lipstick", f"Overall condition: {overall}."
    elif _SCOPE_LIPSTICK.search(text):
        scenario, why = "lipstick", "Condition notes are cosmetic."
    else:
        scenario, why = (
            "medium",
            "Property Condition - General is empty, so that information is not in the price. "
            "The interior is the middle tier.",
        )

    blank = [label for label in blank if label not in {names[key] for key in marked}]
    capex_empty = not marked and not any(
        _field(fields, name) and not _blank_value(_field(fields, name))
        for name in (
            "Roof Condition",
            "Roof Age (Years)",
            "HVAC Condition",
            "HVAC Age (Years)",
            "Water Heater Condition",
            "Water Heater Age (Years)",
            "Plumbing Condition",
            "Plumbing Type",
            "Electrical Condition",
            "Panel Type",
            "Junk Removal Needed?",
        )
    )
    example_keys = (
        ("Roof", "roof"),
        ("HVAC", "hvac"),
        ("Water heater", "water_heater"),
        ("Plumbing", "plumbing"),
        ("Electrical", "electrical"),
        ("Junk", "junk"),
    )
    dollars_for = {label: cost(key) for label, key in example_keys}
    capex_example = None
    possible: list[dict[str, Any]] = []
    if capex_empty:
        lines = [{"label": label, "dollars": dollars_for[label]} for label, _key in example_keys]
        capex_example = {"total": sum(row["dollars"] for row in lines), "lines": lines}
        blank.clear()
    else:
        possible = [
            {"label": label, "dollars": dollars_for[label]}
            for label in blank
            if label in dollars_for
        ]

    return {
        "scenario": scenario,
        "why": why,
        "added": added,
        "left_off": [r for r in left if r["key"] not in added_keys],
        "blank": blank,
        "possible": possible,
        "capex_example": capex_example,
        "interior": interior,
        "exterior": exterior,
        "overall": overall,
        "added_total": sum(int(r["dollars"]) for r in added),
    }


def _capex_dollars(key: str, gla: int | None, book: dict | None = None) -> int:
    """The operator's saved price, or the default mid. Every line, total and example uses this."""
    spec = CAPEX_BASELINES[key]
    saved = _pb().lump_price(book, _pb().CAPEX_PRICES[key], gla)[0]
    if saved is not None:
        return saved
    if key == "roof" and gla and gla >= 200:
        sized = round(gla * float(spec["per_sqft"]))
        lo, hi = spec["range"]
        return int(min(hi, max(lo, sized)))
    return int(spec["mid"])


def _capex_block(statuses: dict[str, str], gla: int | None, book: dict | None = None) -> dict[str, Any]:
    lines = []
    add_on = 0
    catalog = 0
    for key in CAPEX_KEYS:
        spec = CAPEX_BASELINES[key]
        dollars = _capex_dollars(key, gla, book)
        source = _pb().lump_price(book, _pb().CAPEX_PRICES[key], gla)[1]
        yours = source == "your price"
        catalog += dollars
        st = statuses.get(key, "unknown")
        # Blank fields are an inspection flag, not a replacement bill.
        in_add = st == "needs_replacement"
        if in_add:
            add_on += dollars
        lines.append(
            {
                "key": key,
                "label": spec["label"],
                "status": st,
                "baseline_mid": dollars,
                "price_source": source,
                "range": [dollars, dollars] if yours else list(spec["range"]),
                "in_add_on_total": in_add,
                "note": "Your saved price." if yours else spec["note"],
            }
        )
    return {
        "market": "Your saved prices where set, default mids elsewhere (calibrate via rehab_price_book)",
        "lines": lines,
        "catalog_total": catalog,
        "add_on_total": add_on,
        "excluded_good_total": catalog - add_on,
        "rule": (
            "Add-on = CapEx marked needs_replacement. "
            "Unknown stays off the dollar total until someone marks it needs replacement."
        ),
    }


def _site_extras_block(flags: dict[str, bool], book: dict | None = None, gla: int | None = None) -> dict[str, Any]:
    lines = []
    total = 0
    for key, on in (flags or {}).items():
        if not on or key not in SITE_EXTRAS:
            continue
        spec = SITE_EXTRAS[key]
        saved, source = _pb().lump_price(book, _pb().SITE_EXTRA_PRICES[key], gla)
        mid = int(spec["mid"]) if saved is None else saved
        total += mid
        lines.append(
            {
                "key": key,
                "label": spec["label"],
                "detected": True,
                "baseline_mid": mid,
                "price_source": source,
                "range": list(spec["range"]) if saved is None else [mid, mid],
                "note": spec["note"],
            }
        )
    return {
        "lines": lines,
        "add_on_total": total,
        "rule": (
            "Site extras from notes/fields/map hints (pool, fence, rewire, water damage). "
            "Added on top of CapEx — not a substitute for walking the property."
        ),
    }


def _pb():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import price_book  # noqa: PLC0415

    return price_book


def _load_price_book(overrides: dict | None = None) -> tuple[dict[str, Any], Any]:
    """Merged price book (defaults + company overrides) and its module."""
    return _pb().merge_price_book(overrides), _pb()


def _scenario_block(
    gla: int,
    arv: float | None,
    *,
    arv_source: str | None = None,
    book: dict[str, Any] | None = None,
) -> list[dict]:
    rows = []
    rough = (arv_source or "") == "estimatedValue"
    if book is None:
        book, pb = _load_price_book(None)
    else:
        pb = _load_price_book(None)[1]
    terms = pb.deal_terms(book)
    contingency, arv_pct, wholesale_fee = terms["contingency_pct"], terms["arv_pct"], terms["wholesale_fee"]
    for key, default_ppsf, note in SCENARIOS:
        tier = book.get("tiers", {}).get(key)
        ppsf = float(tier["per_sqft"]) if tier else default_ppsf
        price_src = tier["price_source"] if tier else "default"
        base = round(gla * ppsf)
        buffered = round(base * (1 + contingency))
        row: dict[str, Any] = {
            "scenario": key,
            "ppsf": ppsf,
            "price_source": price_src,
            "base": base,
            "buffered": buffered,
            "contingency_pct": contingency,
            "note": note,
        }
        if arv and arv > 0:
            mao = max_offer(arv, buffered, terms)
            row["mao"] = mao
            row["mao_label"] = "Rough MAO" if rough else "MAO"
            row["rehabber_all_in"] = round(mao + buffered)
            row["arv"] = arv
            row["arv_source"] = arv_source or "operator"
            row["arv_pct"] = arv_pct
            row["wholesale_fee"] = wholesale_fee
            row["mao_caveat"] = (
                "Rough MAO uses SiftMap estimatedValue as ARV stand-in. "
                "Does NOT subtract holding, financing, buying/selling costs, CapEx, or site extras. "
                "Walk the property + proper SOW before offering."
                if rough
                else (
                    f"MAO = ARV×{percent(arv_pct)} − buffered interior − ${int(round(wholesale_fee)):,}. "
                    "Does NOT subtract holding/financing/transaction costs, CapEx, or site extras."
                )
            )
        rows.append(row)
    return rows


def _note_text(payload: dict, *, agent: str) -> str:
    """Short board note. Three rows, then what was added and what was left off."""
    subj = payload.get("subject") or {}
    plan = payload.get("rehab_plan") or {}
    who = (agent or "agent").strip().capitalize()
    rec = payload.get("recommended")
    added = int(plan.get("added_total") or 0)
    gla = subj.get("gla")
    try:
        gla_s = f"{int(gla):,} sqft"
    except (TypeError, ValueError):
        gla_s = "sqft n/a"
    beds = subj.get("beds")
    baths = subj.get("baths")
    year = subj.get("year_built")
    lines = [
        f"REHAB — {subj.get('label') or payload.get('address')}",
        f"{gla_s} · {beds or '?'}/{baths or '?'} · built {year or '?'}",
        "",
        f"Recommended: {str(rec).replace('_', ' ')}",
        plan.get("why") or "",
        "",
    ]
    arv = payload.get("arv")
    for row in payload.get("scenarios") or []:
        rehab = int(row["buffered"]) + added
        name = "full gut" if row.get("scenario") == "full_gut" else row["scenario"]
        bit = f"{name:<10} ${rehab:,}"
        mao = row.get("mao_with_add_on", row.get("mao"))
        if arv and mao is not None:
            bit += f"    MAO ${int(mao):,}"
        if row.get("scenario") == rec:
            bit += "    ←"
        lines.append(bit)
    lines.append("")
    terms = payload.get("deal_terms") or {}
    buffer = f" with {percent(terms['contingency_pct'])} contingency" if terms else ""
    if added:
        lines.append(f"Each price is the interior{buffer}, plus the ${added:,} of extras below. Don't add them again.")
    else:
        lines.append(f"Each price is the interior only{buffer}. No extras are in it.")
    if arv and terms:
        lines.append(f"MAO = value x {percent(terms['arv_pct'])} - price - ${terms['wholesale_fee']:,.0f} fee.")
    if arv:
        if payload.get("arv_source") == "estimatedValue":
            lines.append(f"Value ${int(arv):,} — SiftMap estimate, not a closed sale.")
        else:
            lines.append(f"Value ${int(arv):,}")
    lines.append("")
    if plan.get("added"):
        lines.append(f"Extras already in all three: ${added:,}")
        for row in plan["added"]:
            lines.append(f"  {row['label']} — {row['value']} — ${int(row['dollars']):,}")
    if plan.get("left_off"):
        if plan.get("added"):
            lines.append("")
        lines.append("CapEx Assessment says these items are good.")
        for row in plan["left_off"]:
            lines.append(f"  {row['label']} — {row['value']}")
    if plan.get("possible") and (plan.get("left_off") or plan.get("added")):
        lines.append("")
    for row in plan.get("possible") or []:
        lines.append(
            f"{row['label']} — Unknown — assume a possible ${int(row['dollars']):,} add-on"
        )
    example = plan.get("capex_example")
    if example:
        lines.append(
            "CapEx Assessment is empty. Add it and refresh, or assume "
            f"${int(example['total']):,} in extra costs."
        )
        for row in example.get("lines") or []:
            lines.append(f"  {row['label']} — ${int(row['dollars']):,}")
    if plan.get("interior"):
        lines.append("")
        lines.append("Interior")
        lines.append(f"  {plan['interior']}")
    if plan.get("exterior"):
        lines.append("Exterior")
        lines.append(f"  {plan['exterior']}")
    lines.append("")
    lines.append(f"— {who}")
    return "\n".join(lines)


def _basis(line: dict) -> str:
    if line.get("price_source") == "your price":
        return "your price"
    return f"range ${line['range'][0]:,}–${line['range'][1]:,}"


def _digest(payload: dict) -> str:
    subj = payload["subject"]
    cap = payload.get("capex_costs") or {}
    extras = payload.get("site_extras") or {}
    lines = [
        f"**Quick rehab · {subj.get('label') or subj.get('address') or 'subject'}**",
        f"GLA {subj.get('gla'):,} sqft · {subj.get('beds') or '?'} / {subj.get('baths') or '?'} · "
        f"built {subj.get('year_built') or '?'}",
        f"In account: {'yes' if payload.get('in_account') else 'no'}"
        + (f" · CapEx sources: {', '.join(payload.get('capex_sources') or []) or 'none'}"
           if payload.get("in_account") else " · CapEx unknown unless you pass it"),
        "",
        f"Interior $/sqft matrix (base + {percent(payload['deal_terms']['contingency_pct'])} contingency). "
        "CapEx and site extras are not in these rows:",
    ]
    rec = payload.get("recommended")
    for row in payload["scenarios"]:
        mark = " ← recommended" if row["scenario"] == rec else ""
        bit = (
            f"- **{row['scenario']}** ${row['ppsf']}/sqft → base ${row['base']:,} · "
            f"buffered ${row['buffered']:,}{mark}"
        )
        if row.get("mao") is not None:
            label = row.get("mao_label") or "MAO"
            bit += f" · {label} ${row['mao']:,} (interior-only formula)"
        lines.append(bit)

    if payload.get("arv"):
        src = payload.get("arv_source") or "operator"
        lines.append(
            f"Value used for MAO: ${int(payload['arv']):,} "
            f"({'SiftMap estimatedValue — not a verified ARV' if src == 'estimatedValue' else src})"
        )

    lines += ["", "CapEx baselines (add-on to interior):"]
    for line in cap.get("lines") or []:
        flag = "ADD" if line.get("in_add_on_total") else "not added"
        lines.append(f"- **{line['label']}** [{line['status']}/{flag}] ~${line['baseline_mid']:,} ({_basis(line)})")
    lines.append(
        f"**CapEx add-on total (needs replacement only): ${cap.get('add_on_total', 0):,}** · "
        f"catalog mid ${cap.get('catalog_total', 0):,}"
    )

    if extras.get("lines"):
        lines += ["", "Site extras detected (notes / fields / map):"]
        for line in extras["lines"]:
            lines.append(
                f"- **{line['label']}** ~${line['baseline_mid']:,} ({_basis(line)}) — {line['note']}"
                + (" Also in the custom SOW below: count it once." if line.get("in_custom_sow") else "")
            )
        lines.append(f"**Site extras add-on: ${extras.get('add_on_total', 0):,}**")

    pick = next(s for s in payload["scenarios"] if s["scenario"] == rec)
    combo = pick["buffered"] + int(cap.get("add_on_total") or 0) + int(extras.get("add_on_total") or 0)
    lines.append(f"**Matrix interior + CapEx + site extras: ${combo:,}**")

    custom = payload.get("custom_sow")
    if custom:
        lines += ["", "Custom SOW (alongside matrix — `custom-costs.md`):"]
        for row in custom.get("lines") or []:
            lines.append(
                f"- **{row['label']}** {row['qty']:g} {row['unit']} × ${row['unit_cost']:g} "
                f"= ${row['total']:,.0f}"
                + (f" — {row['note']}" if row.get("note") else "")
            )
        lines.append(
            f"**Custom subtotal ${custom['subtotal']:,.0f} + {percent(custom['contingency_pct'])} = buffered ${custom['buffered']:,.0f}**"
        )
        delta = round(custom["buffered"] - pick["buffered"])
        lines.append(
            f"vs matrix **{rec}** buffered interior: "
            f"{'custom higher by' if delta > 0 else 'custom lower by'} ${abs(delta):,.0f} "
            "(compare scope — CapEx still separate on both paths)"
        )

    if pick.get("mao") is not None:
        lines.append(f"**{pick.get('mao_label') or 'MAO'} (interior formula only): ${pick['mao']:,}**")
        if pick.get("mao_caveat"):
            lines.append(pick["mao_caveat"])

    docs = payload.get("documents") or {}
    if docs.get("photo_count"):
        names = ", ".join(p.get("filename") or "?" for p in (docs.get("photos") or [])[:8])
        lines.append(f"DataSift Documents photos ({docs['photo_count']}): {names}")
    if payload.get("dropbox_url"):
        lines.append(f"Dropbox: {payload['dropbox_url']}")
    if payload.get("dimensions"):
        dim = {k: v for k, v in (payload["dimensions"] or {}).items() if k != "lines"}
        lines.append(f"Dimensions source={dim.get('source')}: `{dim}`")

    for f in payload.get("flags") or []:
        lines.append(f"⚠ {f}")
    if not payload.get("in_account"):
        lines.append("")
        lines.append(
            "Address not in the Sift account. Ask the operator if they want it added "
            "(datasift_account add-property / add-from-map) before a board note can land. "
            "Photos on the record Documents tab are the durable place for custom SOW."
        )
    lines.append("")
    lines.append(
        "Matrix (lipstick/medium/full_gut) always runs. Custom SOW is **in addition** when "
        "dimensions/photos exist — priced from custom-costs.md. Photos optional: DataSift "
        "Documents, Dropbox link, or Discord. Holding/financing not in Rough MAO — walk + SOW "
        "before offering."
    )
    if payload.get("note_write") is not None:
        nw = payload["note_write"]
        if isinstance(nw, dict) and nw.get("commit") is False:
            lines.append("Board note previewed — set commit_note=true to post (signed by the agent).")
        elif isinstance(nw, dict) and nw.get("commit") is True:
            lines.append("Board note posted (signed by the agent).")
    return "\n".join(lines)


def run_safely(
    address: str,
    *,
    commit_map: bool = False,
    commit_note: bool = False,
    post_note: bool = True,
    gla: int | None = None,
    arv: float | None = None,
    scenario: str | None = None,
    capex: dict | None = None,
    agent: str = "roma",
    mode: str | None = None,
    dimensions: dict | None = None,
    photo_notes: str | None = None,
    dropbox_url: str | None = None,
    scope: dict | None = None,
    price_book_overrides: dict | None = None,
) -> dict:
    address = (address or "").strip()
    if not address:
        return {"ok": False, "exit_code": 1, "error": "Pass an address."}

    if not os.environ.get("DATASIFT_API_KEY"):
        return {"ok": False, "exit_code": 2, "error": "auth", "detail": "DATASIFT_API_KEY missing"}

    try:
        account = Account()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "exit_code": 2, "error": "auth", "detail": str(e)}

    crm_uuid = None
    in_account = False
    subject: dict[str, Any] = {"label": address}
    caveats: list[str] = []
    capex_sources: list[str] = []
    evidence: dict[str, Any] = {"general": {}}
    extras_flags: dict[str, bool] = {k: False for k in SITE_EXTRAS}
    estimated_value: float | None = None

    try:
        found = address_match.resolve(address, account.find_record(address) or [])
        if found["status"] == "match":
            hit = found["record"]
            crm_uuid = hit.get("uuid") or hit.get("id")
            subject["crm_uuid"] = crm_uuid
            subject["label"] = hit.get("address") or address
            in_account = True
        elif found["status"] == "ambiguous":
            caveats.append(f"CRM record not used: {found['reason']}")
    except (CRMError, DataSiftAuthError) as e:
        caveats.append(f"CRM find skipped: {e}")

    detail: dict = {}
    prop_id = None
    try:
        if crm_uuid:
            try:
                full = account.record(str(crm_uuid))
                prop_id = _int(full.get("dataflik_id") or full.get("dataflikId"))
                addr = full.get("address") if isinstance(full.get("address"), dict) else {}
                if addr:
                    where = address_match.record_fields(full)
                    street = where["street"] or address
                    if where["unit"] and not address_match.unit_of(street):
                        street = f"{street} Unit {where['unit']}"
                    subject["label"] = ", ".join(p for p in (
                        street, where["city"], f"{where['state']} {where['zip']}".strip()) if p)
                    if address_match.compare_record(address, full) == "conflict":
                        caveats.append(f"The record found is {subject['label']}, not {address}. Not using it.")
                        crm_uuid = None
                        prop_id = None
                        in_account = False
                        subject = {"label": address}
                        addr = {}
                if addr:
                    subject["beds"] = _num(full.get("bedrooms") or full.get("beds") or addr.get("bedrooms"))
                    subject["baths"] = _num(full.get("bathrooms") or full.get("baths"))
                    subject["year_built"] = _int(full.get("year_built") or full.get("years_built"))
                    if not gla:
                        gla = _int(
                            full.get("living_square_feet")
                            or full.get("sqft")
                            or full.get("size")
                            or full.get("building_square_feet")
                        )
            except (CRMError, DataSiftAuthError) as e:
                caveats.append(f"CRM record skipped: {e}")

        if crm_uuid:
            crm_capex, evidence, srcs, extras_flags = _capex_from_crm(account, str(crm_uuid))
            capex_sources.extend(srcs)
            # Dimension hints from CapEx/condition free text + board notes already in evidence.
            note_blob = "\n".join(
                [str(v) for v in (evidence.get("fields") or {}).values()]
                + list(evidence.get("notes_hits") or [])
                + [str(v) for v in (evidence.get("general") or {}).values()]
            )
            evidence["dimensions_from_notes"] = _dimensions_from_text(note_blob)
            # Broader note pull for dimensions (not only CapEx hits).
            try:
                for n in account.record_notes(str(crm_uuid), limit=25) or []:
                    text = n.get("message") or n.get("text") or n.get("body") or ""
                    got = _dimensions_from_text(str(text))
                    if got:
                        evidence["dimensions_from_notes"] = _merge_dimensions(
                            evidence.get("dimensions_from_notes"), got
                        )
            except (CRMError, DataSiftAuthError):
                pass
        else:
            crm_capex = {k: "unknown" for k in CAPEX_KEYS}
            evidence = {
                "fields": {},
                "notes_hits": [],
                "general": {},
                "extra_hits": [],
                "dimensions_from_notes": {},
            }

        # Operator/model overrides win over CRM.
        capex_n = _normalize_capex(crm_capex)
        if isinstance(capex, dict) and capex:
            for k, v in _normalize_capex(capex).items():
                if str((capex or {}).get(k) or "").strip():
                    capex_n[k] = v
            capex_sources.append("operator_args")

        find = account.map_find(address)
        prop_id = prop_id or _pick_map_id(find)
        row = (find.get("properties") or [None])[0] if isinstance(find, dict) else None
        if isinstance(row, dict):
            subject["label"] = row.get("address") or subject.get("label")
            subject["beds"] = subject.get("beds") or _num(row.get("bedrooms"))
            subject["baths"] = subject.get("baths") or _num(row.get("bathrooms"))
            subject["county"] = row.get("county") or subject.get("county")
            if not gla:
                gla = _int(row.get("squareFeet") or row.get("living_square_feet") or row.get("size"))
            estimated_value = estimated_value or _num(row.get("estimatedValue") or row.get("estimated_value"))
            _scan_map_for_extras(row, extras_flags, evidence.setdefault("extra_hits", []))

        if not prop_id and not gla:
            return {
                "ok": False,
                "exit_code": 3,
                "error": "no_siftmap_match",
                "address": address,
                "in_account": in_account,
                "offer_add_to_account": not in_account,
                "fix": "No SiftMap hit and no GLA. Pass gla= or a better address.",
            }

        if prop_id and not gla:
            open_map = commit_map or bool(crm_uuid)
            wrap = account.map_detail(prop_id, commit=open_map)
            if not open_map:
                return {
                    "ok": False,
                    "exit_code": 4,
                    "error": "map_detail_needs_commit",
                    "address": address,
                    "property_id": prop_id,
                    "preview": wrap,
                    "in_account": in_account,
                    "offer_add_to_account": not in_account,
                    "fix": "Opening SiftMap detail costs usage. Re-run with commit_map=true after confirm.",
                }
            detail = wrap.get("detail") if isinstance(wrap, dict) else {}
            if not isinstance(detail, dict):
                detail = {}
            _scan_map_for_extras(detail, extras_flags, evidence.setdefault("extra_hits", []))
            estimated_value = estimated_value or _num(
                detail.get("estimatedValue")
                or detail.get("estimated_value")
                or detail.get("avm")
            )
    except DataSiftAuthError as e:
        return {"ok": False, "exit_code": 2, "error": "auth", "detail": str(e)}
    except CRMError as e:
        if gla:
            caveats.append(f"SiftMap skipped: {e}")
            capex_n = _normalize_capex(capex) if capex else {k: "unknown" for k in CAPEX_KEYS}
        else:
            return {"ok": False, "exit_code": 1, "error": "crm", "detail": str(e)}

    from_detail = _subject_from_detail(detail) if detail else {}
    for k, v in from_detail.items():
        if v is not None and v != "":
            subject[k] = v
    if gla:
        subject["gla"] = int(gla)
    if not subject.get("address"):
        subject["address"] = address
    if estimated_value is None:
        estimated_value = _num(subject.get("estimated_value"))
    if estimated_value is not None:
        subject["estimated_value"] = estimated_value

    sqft = _int(subject.get("gla"))
    if not sqft or sqft < 200:
        return {
            "ok": False,
            "exit_code": 1,
            "error": "missing_gla",
            "subject": subject,
            "in_account": in_account,
            "offer_add_to_account": not in_account,
            "fix": "Need living sqft (GLA). Pass gla= if SiftMap didn't return it.",
        }

    if any(extras_flags.values()) and "site_extras" not in capex_sources:
        capex_sources.append("site_extras")

    # Prices first: every line, total and example below uses the same book.
    book, pb = _load_price_book(price_book_overrides)
    marked = {k: v for k, v in _normalize_capex(capex).items() if str(capex.get(k) or "").strip()} \
        if isinstance(capex, dict) else {}
    plan = _rehab_plan((evidence.get("fields") or {}) if isinstance(evidence, dict) else {}, sqft,
                       book=book, marked=marked)
    prefer = (scenario or "").strip().lower().replace(" ", "_")
    if prefer in ("lipstick", "medium", "full_gut"):
        recommended = prefer
        plan["why"] = f"You asked for {prefer.replace('_', ' ')}."
        flags = [f"operator preferred {prefer}"]
    else:
        recommended = plan["scenario"]
        flags = [plan["why"]]
    flags.extend(caveats)
    for row in plan["added"]:
        if row["key"] in capex_n:
            capex_n[row["key"]] = "needs_replacement"
    for row in plan["left_off"]:
        if row["key"] in capex_n and capex_n[row["key"]] != "needs_replacement":
            capex_n[row["key"]] = "good"

    arv_n = _num(arv)
    arv_source: str | None = None
    if arv_n and arv_n > 0:
        arv_source = "operator"
    elif estimated_value and estimated_value > 0:
        arv_n = estimated_value
        arv_source = "estimatedValue"
        flags.append(
            "ARV not provided — using SiftMap estimatedValue for Rough MAO "
            "(not a verified after-repair value)."
        )

    if book.get("interview_needed"):
        flags.append(
            "Price book is using defaults — ask if they want to run the cost-calibration interview."
        )

    scenarios = _scenario_block(sqft, arv_n, arv_source=arv_source, book=book)
    pick = next(s for s in scenarios if s["scenario"] == recommended)
    capex_costs = _capex_block(capex_n, sqft, book)
    terms = pb.deal_terms(book)
    if arv_n and plan.get("added_total"):
        for row in scenarios:
            row["mao_with_add_on"] = max_offer(arv_n, row["buffered"] + int(plan["added_total"]), terms)
    site_extras = _site_extras_block(extras_flags, book, sqft)

    # Photos on DataSift Documents (optional). Dropbox link is optional too.
    documents = None
    if crm_uuid:
        documents = _list_record_photos(account, str(crm_uuid))
        if documents.get("photo_count"):
            flags.append(
                f"{documents['photo_count']} image(s) on DataSift Documents — "
                "review interior/exterior and pass dimensions for custom SOW."
            )
    dropbox = (dropbox_url or "").strip() or None
    if dropbox:
        flags.append("Dropbox link provided — review photos, then pass dimensions/scope.")

    if photo_notes:
        _scan_text_for_extras(
            photo_notes, extras_flags, evidence.setdefault("extra_hits", [])
        )
        # Recompute site extras after photo-note scan.
        site_extras = _site_extras_block(extras_flags, book, sqft)

    # Dimensions: operator args > photo_notes text > board notes. scope flags merge in.
    dim_notes = (evidence.get("dimensions_from_notes") if isinstance(evidence, dict) else None) or {}
    dim_from_photo_notes = _dimensions_from_text(photo_notes or "")
    if photo_notes and dim_from_photo_notes:
        dim_from_photo_notes["source"] = dim_from_photo_notes.get("source") or "photo_estimate"
    dim_args = _normalize_dimensions(dimensions)
    if dim_args and "source" not in dim_args:
        dim_args["source"] = "operator"
    if isinstance(scope, dict) and scope:
        # Booleans like do_kitchen / do_paint / demo / appliances
        for k, v in scope.items():
            if k in dim_args and dim_args[k] not in (None, ""):
                continue
            if isinstance(v, bool):
                if v:
                    dim_args[k] = True if k.startswith("do_") else v
            elif v is not None and str(v).strip() != "":
                dim_args[k] = v
        dim_args.setdefault("source", "operator")
    dims_merged = _merge_dimensions(dim_notes, dim_from_photo_notes, dim_args)

    mode_n = (mode or "").strip().lower() or "auto"
    want_custom = mode_n in ("custom", "both") or (
        mode_n == "auto" and bool(dims_merged)
    )
    custom = None
    if want_custom and dims_merged:
        custom = _custom_sow(
            dims_merged,
            gla=sqft,
            extras=extras_flags,
            baths_subject=_num(subject.get("baths")),
            contingency_pct=terms["contingency_pct"],
            book=book,
        )
    elif mode_n in ("custom", "both") and not dims_merged:
        flags.append(
            "Custom mode requested but no dimensions yet — add photos on the DataSift "
            "record, paste a Dropbox link, or pass dimensions (kitchen/baths/flooring SF)."
        )

    # Site-extras $ still listed; if custom already priced pool/fence lines, note overlap.
    interior_plus_capex = pick["buffered"] + int(plan["added_total"])
    if custom and site_extras.get("lines"):
        custom_keys = {r["key"] for r in custom.get("lines") or []}
        overlap = {"pool": {"pool_resurface"}, "fence": {"fence_lf", "fence_repair_lf"}}
        for row in site_extras["lines"]:
            row["in_custom_sow"] = bool(overlap.get(row["key"], set()) & custom_keys)
        # What to add to the custom total, so a repair it already prices isn't charged twice.
        site_extras["add_to_custom_total"] = sum(r["baseline_mid"] for r in site_extras["lines"] if not r["in_custom_sow"])
        if extras_flags.get("pool") and "pool_resurface" in custom_keys:
            flags.append("Pool priced on custom SOW — CapEx-style site_extras pool mid is informational.")
        if extras_flags.get("fence") and (
            "fence_lf" in custom_keys or "fence_repair_lf" in custom_keys
        ):
            flags.append("Fence priced on custom SOW — site_extras fence mid is informational.")

    estimate_kind = "quick+custom" if custom else "quick"
    payload: dict[str, Any] = {
        "ok": True,
        "exit_code": 0,
        "mode": mode_n,
        "estimate_kind": estimate_kind,
        "address": address,
        "property_id": prop_id,
        "in_account": in_account,
        "offer_add_to_account": not in_account,
        "subject": subject,
        "arv": arv_n,
        "arv_source": arv_source,
        "capex": capex_n,
        "capex_sources": capex_sources,
        "capex_evidence": evidence,
        "capex_costs": capex_costs,
        "site_extras": site_extras,
        "documents": documents,
        "dropbox_url": dropbox,
        "dimensions": dims_merged or None,
        "photo_notes": (photo_notes or "").strip() or None,
        "custom_sow": custom,
        "recommended": recommended,
        "rehab_plan": plan,
        "recommended_buffered": pick["buffered"],
        "recommended_base": pick["base"],
        "interior_plus_capex_add_on": interior_plus_capex,
        "scenarios": scenarios,
        "flags": flags,
        "interview_needed": bool(book.get("interview_needed")),
        "price_revision": book["revision"],
        "deal_terms": terms,
        "price_snapshot": pb.snapshot(book),
        "photo_sources_hint": (
            "Photos optional: (1) upload to DataSift property Documents, "
            "(2) Dropbox share link, or (3) Discord attachments. "
            "Custom SOW uses references/custom-costs.md + dimensions — alongside the matrix, not instead."
        ),
        "detailed_hint": (
            "Read references/photo-custom-sow.md + references/custom-costs.md. "
            "Map interior/exterior photos → dimensions/scope → re-run. "
            "Matrix always stays; custom is additive."
        ),
        "note": (
            "Digest under your reply. ONE short paragraph: matrix recommended $, "
            "custom buffered $ if present, CapEx add-on, photo source (Documents/Dropbox/"
            "Discord/notes), Rough MAO caveat if estimatedValue. Offer more photos to tighten. "
            "Numbers from the tool only."
        ),
    }

    note = _note_text(payload, agent=agent)
    payload["board_note"] = note
    payload["_attach_text"] = note
    payload["note"] = (
        "The block under the reply is the message-board note. One sentence. Do not retype it."
    )
    confirmed = bool(crm_uuid) and address_match.compare(address, str(subject.get("label") or "")) == "match"
    if post_note and confirmed:
        payload["note_write"] = account.add_note(str(crm_uuid), note, commit=commit_note)
    elif post_note and crm_uuid:
        payload["note_write"] = None
        payload["flags"] = list(payload["flags"]) + [
            f"The record found ({subject.get('label')}) did not confirm this exact address — skipped message board."
        ]
    elif post_note and not crm_uuid:
        payload["note_write"] = None
        payload["flags"] = list(payload["flags"]) + [
            "No CRM record — skipped message board. Ask if they want it added first."
        ]

    return payload


def main() -> None:
    p = argparse.ArgumentParser(description="Quick rehab matrix + optional custom SOW")
    p.add_argument("address")
    p.add_argument("--commit-map", action="store_true")
    p.add_argument("--commit-note", action="store_true")
    p.add_argument("--no-note", action="store_true")
    p.add_argument("--gla", type=int)
    p.add_argument("--arv", type=float)
    p.add_argument("--scenario", choices=["lipstick", "medium", "full_gut"])
    p.add_argument("--agent", default="roma")
    p.add_argument("--capex-json", help='JSON CapEx overrides, e.g. {"roof":"good"}')
    p.add_argument("--mode", choices=["auto", "quick", "custom", "both"], default="auto")
    p.add_argument("--dimensions-json", help="JSON dimensions for custom SOW")
    p.add_argument("--scope-json", help="JSON scope flags (do_kitchen, demo, appliances, …)")
    p.add_argument("--photo-notes", default="")
    p.add_argument("--dropbox-url", default="")
    args = p.parse_args()
    capex = json.loads(args.capex_json) if args.capex_json else None
    dimensions = json.loads(args.dimensions_json) if args.dimensions_json else None
    scope = json.loads(args.scope_json) if args.scope_json else None
    out = run_safely(
        args.address,
        commit_map=args.commit_map,
        commit_note=args.commit_note,
        post_note=not args.no_note,
        gla=args.gla,
        arv=args.arv,
        scenario=args.scenario,
        capex=capex,
        agent=args.agent,
        mode=args.mode,
        dimensions=dimensions,
        photo_notes=args.photo_notes or None,
        dropbox_url=args.dropbox_url or None,
        scope=scope,
    )
    print(json.dumps({k: v for k, v in out.items() if not str(k).startswith("_")}, indent=2, default=str))
    if out.get("_attach_text"):
        print("\n--- digest ---\n" + out["_attach_text"])


if __name__ == "__main__":
    main()
