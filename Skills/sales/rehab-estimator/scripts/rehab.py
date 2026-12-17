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

from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402

SCENARIOS = (
    ("lipstick", 15, "Interior cosmetic — paint, hardware, fixtures, clean; CapEx separate"),
    ("medium", 25, "Interior refresh — kitchen/bath/flooring/paint; CapEx separate"),
    ("full_gut", 50, "Heavy interior reno; CapEx still listed as add-on (not double-count silently)"),
)
CONTINGENCY = 0.10
WHOLESALE_FEE = 15_000
ARV_PCT = 0.70

# Florida / FCRE mid baselines (labor+materials). Interior matrix does NOT include these.
# Roof scales lightly with GLA; others are lump midpoints from SKILL CapEx + cheat sheet.
CAPEX_BASELINES: dict[str, dict[str, Any]] = {
    "roof": {
        "label": "Roof",
        "mid": 15_000,
        "range": (12_000, 18_000),
        "per_sqft": 11.0,  # ~$11/sqft living as rough FL mid when GLA known
        "unit": "EA",
        "note": "FL asphalt tear-off mid. Prefer GLA×$11 when sizing; clamp to range.",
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
    s = str(raw or "").strip().lower()
    if not s:
        return None
    if s in ("unknown", "unsure", "n/a", "na", "?"):
        return "unknown"
    if s in ("no", "none"):
        return "good"  # junk / debris "No" = not needed
    if s in ("yes",):
        return "needs_replacement"
    if re.search(r"\b(need|replace|fail|poor|bad|present|major)\b", s):
        return "needs_replacement"
    if re.search(r"\b(good|insur|ok|fine|recent|new)\b", s):
        return "good"
    if "unknown" in s or "unsure" in s:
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


def _line(key: str, qty: float, *, note: str = "") -> dict[str, Any] | None:
    spec = CUSTOM_COSTS.get(key)
    if not spec or qty is None or qty <= 0:
        return None
    waste = float(spec.get("waste") or 0)
    bill_qty = qty * (1 + waste)
    total = round(bill_qty * float(spec["mid"]), 2)
    return {
        "key": key,
        "label": spec["label"],
        "unit": spec["unit"],
        "qty": round(qty, 2),
        "bill_qty": round(bill_qty, 2),
        "unit_cost": float(spec["mid"]),
        "total": total,
        "note": note,
    }


def _custom_sow(
    dims: dict[str, Any],
    *,
    gla: int | None,
    extras: dict[str, bool] | None = None,
    baths_subject: float | None = None,
) -> dict[str, Any] | None:
    """Build cheat-sheet custom SOW from dimensions / photo-derived qty. Additive to matrix."""
    if not dims and not (extras and any((extras or {}).values())):
        return None

    lines: list[dict[str, Any]] = []
    extras = extras or {}

    def add(key: str, qty: float, note: str = "") -> None:
        row = _line(key, qty, note=note)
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
    contingency_pct = CONTINGENCY
    contingency = round(subtotal * contingency_pct, 2)
    buffered = round(subtotal + contingency, 2)
    return {
        "pricing": "references/custom-costs.md (cheat sheet mid)",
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

    try:
        notes = account.record_notes(crm_uuid, limit=25)
    except (CRMError, DataSiftAuthError) as e:
        return statuses, evidence, sources + [f"notes skipped: {e}"], extras

    for n in notes or []:
        text = n.get("message") or n.get("text") or n.get("body") or ""
        if not str(text).strip():
            continue
        _scan_text_for_extras(str(text), extras, evidence["extra_hits"])
        for pat, ckey, st in _NOTE_HINTS:
            if re.search(pat, str(text), re.I):
                statuses[ckey] = _merge_status(statuses[ckey], st)
                evidence["notes_hits"].append(str(text)[:180])
                break
    if evidence["notes_hits"]:
        sources.append("message_board")

    # Soft floors / flood → water_damage extra + plumbing unknown
    gen = evidence.get("general") or {}
    for gkey in ("soft_floors", "flood_mold"):
        st = _parse_condition(gen.get(gkey))
        if st in ("needs_replacement", "unknown") and gen.get(gkey):
            # Yes / Present style answers trip needs_replacement; blank skipped above.
            if st == "needs_replacement" or str(gen.get(gkey)).strip().lower() in ("yes", "present"):
                extras["water_damage"] = True
                statuses["plumbing"] = _merge_status(statuses["plumbing"], "unknown")
                sources.append(gkey)

    if any(extras.values()):
        sources.append("site_extras")

    return statuses, evidence, sources, extras


def _pick_scenario(capex: dict[str, str], prefer: str | None) -> tuple[str, list[str]]:
    flags: list[str] = []
    prefer = (prefer or "").strip().lower().replace(" ", "_")
    if prefer in ("lipstick", "medium", "full_gut"):
        return prefer, [f"operator preferred {prefer}"]

    systems = ("roof", "hvac", "water_heater", "plumbing", "electrical")
    needs = sum(1 for k in systems if capex.get(k) == "needs_replacement")
    unknowns = sum(1 for k in systems if capex.get(k) == "unknown")
    bad = needs + unknowns

    if needs >= 3 or bad >= 3:
        choice = "full_gut"
    elif needs >= 1 or bad >= 1:
        choice = "medium"
    else:
        choice = "lipstick"

    if unknowns:
        bump = {"lipstick": "medium", "medium": "full_gut", "full_gut": "full_gut"}[choice]
        if bump != choice:
            flags.append(f"bumped {choice} → {bump} ({unknowns} CapEx unknown)")
            choice = bump
        else:
            flags.append(f"{unknowns} CapEx unknown — already at full_gut; inspection contingency")
    if needs:
        flags.append(f"{needs} CapEx needs_replacement")
    return choice, flags


def _capex_dollars(key: str, gla: int | None) -> int:
    spec = CAPEX_BASELINES[key]
    if key == "roof" and gla and gla >= 200:
        sized = round(gla * float(spec["per_sqft"]))
        lo, hi = spec["range"]
        return int(min(hi, max(lo, sized)))
    return int(spec["mid"])


def _capex_block(statuses: dict[str, str], gla: int | None) -> dict[str, Any]:
    lines = []
    add_on = 0
    catalog = 0
    for key in CAPEX_KEYS:
        spec = CAPEX_BASELINES[key]
        dollars = _capex_dollars(key, gla)
        catalog += dollars
        st = statuses.get(key, "unknown")
        in_add = st in ("needs_replacement", "unknown")
        if in_add:
            add_on += dollars
        lines.append(
            {
                "key": key,
                "label": spec["label"],
                "status": st,
                "baseline_mid": dollars,
                "range": list(spec["range"]),
                "in_add_on_total": in_add,
                "note": spec["note"],
            }
        )
    return {
        "market": "FL mid baselines (FCRE CapEx sheet)",
        "lines": lines,
        "catalog_total": catalog,
        "add_on_total": add_on,
        "excluded_good_total": catalog - add_on,
        "rule": (
            "Add-on = sum of CapEx marked needs_replacement or unknown. "
            "good items stay in the catalog for inspection risk but $0 in add-on."
        ),
    }


def _site_extras_block(flags: dict[str, bool]) -> dict[str, Any]:
    lines = []
    total = 0
    for key, on in (flags or {}).items():
        if not on or key not in SITE_EXTRAS:
            continue
        spec = SITE_EXTRAS[key]
        mid = int(spec["mid"])
        total += mid
        lines.append(
            {
                "key": key,
                "label": spec["label"],
                "detected": True,
                "baseline_mid": mid,
                "range": list(spec["range"]),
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


def _scenario_block(
    gla: int,
    arv: float | None,
    *,
    arv_source: str | None = None,
) -> list[dict]:
    rows = []
    rough = (arv_source or "") == "estimatedValue"
    for key, ppsf, note in SCENARIOS:
        base = round(gla * ppsf)
        buffered = round(base * (1 + CONTINGENCY))
        row: dict[str, Any] = {
            "scenario": key,
            "ppsf": ppsf,
            "base": base,
            "buffered": buffered,
            "contingency_pct": CONTINGENCY,
            "note": note,
        }
        if arv and arv > 0:
            mao = round(arv * ARV_PCT - buffered - WHOLESALE_FEE)
            row["mao"] = mao
            row["mao_label"] = "Rough MAO" if rough else "MAO"
            row["rehabber_all_in"] = round(mao + buffered)
            row["arv"] = arv
            row["arv_source"] = arv_source or "operator"
            row["arv_pct"] = ARV_PCT
            row["wholesale_fee"] = WHOLESALE_FEE
            row["mao_caveat"] = (
                "Rough MAO uses SiftMap estimatedValue as ARV stand-in. "
                "Does NOT subtract holding, financing, buying/selling costs, CapEx, or site extras. "
                "Walk the property + proper SOW before offering."
                if rough
                else (
                    "MAO = ARV×70% − buffered interior − $15k. "
                    "Does NOT subtract holding/financing/transaction costs, CapEx, or site extras."
                )
            )
        rows.append(row)
    return rows


def _note_text(payload: dict, *, agent: str) -> str:
    subj = payload.get("subject") or {}
    pick = next(s for s in payload["scenarios"] if s["scenario"] == payload["recommended"])
    cap = payload.get("capex_costs") or {}
    extras = payload.get("site_extras") or {}
    who = (agent or "agent").strip().capitalize()
    lines = [
        f"QUICK REHAB — {subj.get('label') or payload.get('address')}",
        f"GLA {subj.get('gla'):,} · recommended **{payload['recommended']}** "
        f"interior buffered ${pick['buffered']:,} (${pick['ppsf']}/sqft × GLA × 1.10)",
        f"CapEx add-on (needs/unknown): ${cap.get('add_on_total', 0):,} · "
        f"full CapEx catalog mid ${cap.get('catalog_total', 0):,}",
    ]
    if extras.get("add_on_total"):
        lines.append(f"Site extras (pool/fence/rewire/water): ${extras['add_on_total']:,}")
    custom = payload.get("custom_sow") or {}
    if custom.get("buffered"):
        lines.append(
            f"Custom SOW (photos/dims, cheat sheet): buffered ${int(custom['buffered']):,} "
            f"(subtotal ${int(custom.get('subtotal') or 0):,} + 10%) — alongside matrix"
        )
    lines.append(
        "Matrix interior + CapEx + site extras: "
        f"${pick['buffered'] + int(cap.get('add_on_total') or 0) + int(extras.get('add_on_total') or 0):,}"
    )
    if pick.get("mao") is not None:
        label = pick.get("mao_label") or "MAO"
        src = pick.get("arv_source") or "ARV"
        lines.append(
            f"{label} at recommended (interior-only formula): ${pick['mao']:,} "
            f"(value source: {src}; ×70% − buffered interior − $15k). "
            "Holding/CapEx/extras not in formula — walk + SOW before offer."
        )
    if payload.get("dropbox_url"):
        lines.append(f"Dropbox: {payload['dropbox_url']}")
    docs = payload.get("documents") or {}
    if docs.get("photo_count"):
        lines.append(f"DataSift Documents photos: {docs['photo_count']}")
    lines.append(
        "Matrix always on. Custom SOW when dims/photos exist (custom-costs.md). "
        "Photos optional: DataSift Documents, Dropbox link, or Discord."
    )
    lines.append(f"— {who} (rehab-estimator)")
    return "\n".join(lines)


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
        "Interior $/sqft matrix (base × 1.10) — CapEx / site extras are separate:",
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
        flag = "ADD" if line.get("in_add_on_total") else "ok"
        lines.append(
            f"- **{line['label']}** [{line['status']}/{flag}] ~${line['baseline_mid']:,} "
            f"(range ${line['range'][0]:,}–${line['range'][1]:,})"
        )
    lines.append(
        f"**CapEx add-on total (needs + unknown): ${cap.get('add_on_total', 0):,}** · "
        f"catalog mid ${cap.get('catalog_total', 0):,}"
    )

    if extras.get("lines"):
        lines += ["", "Site extras detected (notes / fields / map):"]
        for line in extras["lines"]:
            lines.append(
                f"- **{line['label']}** ~${line['baseline_mid']:,} "
                f"(range ${line['range'][0]:,}–${line['range'][1]:,}) — {line['note']}"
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
            f"**Custom subtotal ${custom['subtotal']:,.0f} + 10% = buffered ${custom['buffered']:,.0f}**"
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
) -> dict:
    address = (address or "").strip()
    if not address:
        return {"ok": False, "exit_code": 1, "error": "Pass an address."}

    if not (os.environ.get("DATASIFT_API_KEY") or os.environ.get("REISIFT_API_KEY")):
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
    evidence: dict[str, Any] = {}
    extras_flags: dict[str, bool] = {k: False for k in SITE_EXTRAS}
    estimated_value: float | None = None

    try:
        hits = account.find_record(address)
        if hits:
            crm_uuid = hits[0].get("uuid") or hits[0].get("id")
            subject["crm_uuid"] = crm_uuid
            subject["label"] = hits[0].get("address") or address
            in_account = True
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
                    subject["label"] = (
                        f"{addr.get('street') or addr.get('address_1') or address}, "
                        f"{addr.get('city') or ''}, {addr.get('state') or ''} "
                        f"{addr.get('postal_code') or addr.get('zip') or ''}"
                    ).strip(", ")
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

    recommended, flags = _pick_scenario(capex_n, scenario)
    flags.extend(caveats)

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

    scenarios = _scenario_block(sqft, arv_n, arv_source=arv_source)
    pick = next(s for s in scenarios if s["scenario"] == recommended)
    capex_costs = _capex_block(capex_n, sqft)
    site_extras = _site_extras_block(extras_flags)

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
        site_extras = _site_extras_block(extras_flags)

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
        )
    elif mode_n in ("custom", "both") and not dims_merged:
        flags.append(
            "Custom mode requested but no dimensions yet — add photos on the DataSift "
            "record, paste a Dropbox link, or pass dimensions (kitchen/baths/flooring SF)."
        )

    # Site-extras $ still listed; if custom already priced pool/fence lines, note overlap.
    interior_plus_capex = (
        pick["buffered"]
        + int(capex_costs["add_on_total"])
        + int(site_extras["add_on_total"])
    )
    if custom and site_extras.get("lines"):
        custom_keys = {r["key"] for r in custom.get("lines") or []}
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
        "recommended_buffered": pick["buffered"],
        "recommended_base": pick["base"],
        "interior_plus_capex_add_on": interior_plus_capex,
        "scenarios": scenarios,
        "flags": flags,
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

    note_result = None
    if post_note and crm_uuid:
        note_result = account.add_note(
            str(crm_uuid),
            _note_text(payload, agent=agent),
            commit=commit_note,
        )
        payload["note_write"] = note_result
    elif post_note and not crm_uuid:
        payload["note_write"] = None
        payload["flags"] = list(payload["flags"]) + [
            "No CRM record — skipped message board. Ask if they want it added first."
        ]

    payload["_attach_text"] = _digest(payload)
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
