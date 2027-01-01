"""Rehab price-book loader, interview planner, and override merger.

Ships defaults only in `resources/price_book.json`. Company-specific overrides
live in the caller's durable store (e.g. `kv_state` keyed by company/account),
never written back into the skill folder so cloning a skill never copies
company prices.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_RESOURCES = Path(__file__).resolve().parent.parent / "resources" / "price_book.json"
VALID_UNITS = ("per_sqft", "per_lf", "per_unit", "flat", "pct")

# Which saved prices stand for each CapEx line, site extra and custom line. The first one the operator
# set wins. A pool is one repair wherever it shows up, so either of its two prices covers both.
CAPEX_PRICES = {key: (f"capex_{key}",) for key in ("roof", "hvac", "water_heater", "plumbing", "electrical", "junk")}
SITE_EXTRA_PRICES = {"pool": ("extra_pool", "pool_repairs"), "fence": ("extra_fence",), "rewire": ("extra_rewire",),
                     "water_damage": ("extra_water_damage",)}
# (saved prices, how many of the book's units one line unit is). A patch is the length its default price
# buys. A line with no matching repair in the book (baths, misc trim, fence repair) stays on its default. REF = the item's own quantity on the
# reference house, for lines that are one lump for the whole house.
REF = "ref_qty"
_WALL = 1 / 3.5  # the book prices paint per floor sqft; the line counts wall sqft
CUSTOM_PRICES: dict[str, tuple[tuple[str, ...], Any]] = {
    "lvp": (("lvp",), 1), "carpet": (("carpet",), 1), "tile": (("ceramic_tile",), 1),
    "paint": (("paint_walls_ceil_trim",), _WALL), "primer": (("primer",), _WALL),
    "drywall_sf": (("sheetrock_walls_ceil",), 1), "drywall_punch": (("drywall_punch",), 1),
    "kitchen_cabinets_lg": (("kitchen_cabinets",), REF), "kitchen_cabinets_sm": (("kitchen_cabinets",), 15),
    "countertop": (("granite_countertop",), REF),
    "light_fixtures": (("light_fixtures",), REF), "outlets_switches": (("plugs_switches",), REF),
    "door_interior": (("interior_prehung_door",), 1), "door_exterior": (("ext_front_door",), 1),
    "window": (("windows_standard",), 1),
    "appliances_ss": (("appliances_ss",), 1), "appliances_wb": (("appliances_wb",), 1),
    "cleanup_light": (("cleanup_light",), 1), "demo_moderate": (("demo_dumpster",), 1),
    "power_wash": (("power_wash",), 1), "landscaping_basic": (("landscape_avg",), 1),
    "soffit_patch": (("soffit_lf",), 25), "fascia_patch": (("fascia_lf",), 33), "gutter_repair": (("gutters_lf",), 20),
    "fence_lf": (("fence_wood_lf",), 1), "pool_resurface": (SITE_EXTRA_PRICES["pool"], 1),
}


def _yours(book: dict[str, Any] | None, keys: tuple[str, ...]) -> dict[str, Any] | None:
    items = (book or {}).get("items") or {}
    return next((items[k] for k in keys if items.get(k, {}).get("price_source") == "your price"), None)


def _wrong_unit(item: dict[str, Any]) -> str:
    return f"default (your saved price is {item['unit'].replace('_', ' ')}, which doesn't fit this line)"


def lump_price(book: dict[str, Any] | None, keys: tuple[str, ...], gla: int | None) -> tuple[int | None, str]:
    """What the operator charges for a whole CapEx or site item on this house, and where it came from.
    None = use the default price."""
    item = _yours(book, keys)
    if item is None:
        return None, "default"
    if item["unit"] in ("flat", "per_unit"):
        return round(float(item["price"])), "your price"
    if item["unit"] == "per_sqft" and gla:
        return round(float(item["price"]) * gla), "your price"
    return None, _wrong_unit(item)


def custom_price(book: dict[str, Any] | None, line: str) -> tuple[float | None, str]:
    """The operator's price for one unit of a custom line, and where it came from. None = use the default."""
    keys, each = CUSTOM_PRICES.get(line, ((), 1))
    item = _yours(book, keys)
    if item is None:
        return None, "default"
    if item["unit"] == item.get("default_unit"):
        return float(item["price"]) * (float(item.get("ref_qty") or 1) if each == REF else each), "your price"
    if item["unit"] == "flat" and each == REF:
        return float(item["price"]), "your price"
    return None, _wrong_unit(item)


def _number(value: Any, what: str, *, above_zero: bool = False) -> float:
    """A usable price or quantity, or ValueError saying what's wrong. Nothing confirms its way past this."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{what} must be a number.")
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise ValueError(f"{what} must be a number.") from None
    if not math.isfinite(number):
        raise ValueError(f"{what} must be a real number.")
    if number < 0 or above_zero and number == 0:
        raise ValueError(f"{what} must be more than 0." if above_zero else f"{what} can't be negative.")
    return number


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_defaults() -> dict[str, Any]:
    with _RESOURCES.open("r", encoding="utf-8") as f:
        return json.load(f)


def revision(overrides: dict[str, Any] | None) -> str:
    """Content id of a saved book. Edit history and timestamps don't change the prices, so they don't count."""
    ov = overrides if isinstance(overrides, dict) else {}
    prices = {k: v for k, v in ov.items() if k != "history"}
    raw = json.dumps({"defaults": load_defaults().get("version"), "book": prices}, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def deal_terms(book: dict[str, Any]) -> dict[str, float]:
    """The offer terms every rehab, note, underwrite and export uses (`deal_packet.max_offer`)."""
    deal = book["deal_defaults"]
    terms = {"arv_pct": float(deal["mao_arv_pct"]["price"])}
    for key in ("contingency_pct", "wholesale_fee", "sell_closing_pct", "buy_closing_pct",
                "monthly_carrying", "interest_rate_apr"):
        terms[key] = float(deal[key]["price"])
    return terms


def effective_price(entry: dict[str, Any]) -> float:
    """Return all-in unit price: `material + labor` when split, else `price`."""
    mat = entry.get("material")
    lab = entry.get("labor")
    if mat is not None or lab is not None:
        return round(float(mat or 0.0) + float(lab or 0.0), 4)
    return float(entry.get("price", 0.0))


def is_calibrated(overrides: dict[str, Any] | None) -> bool:
    if not isinstance(overrides, dict):
        return False
    return bool(
        overrides.get("items")
        or overrides.get("deal_defaults")
        or overrides.get("tiers")
        or overrides.get("custom_items")
    )


def interview_needed(overrides: dict[str, Any] | None) -> bool:
    if not isinstance(overrides, dict):
        return True
    if overrides.get("interview_completed") is True or overrides.get("interview_skipped") is True:
        return False
    return True


def merge_price_book(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge company overrides onto shipped defaults without mutating either."""
    base = load_defaults()
    ov = overrides if isinstance(overrides, dict) else {}

    ref = dict(base["reference_house"])
    if isinstance(ov.get("reference_house"), dict):
        for k in ("beds", "baths", "sqft"):
            if ov["reference_house"].get(k) is not None:
                ref[k] = ov["reference_house"][k]

    items: dict[str, dict[str, Any]] = {}
    ov_items = ov.get("items") if isinstance(ov.get("items"), dict) else {}
    for key, spec in base["items"].items():
        merged = copy.deepcopy(spec)
        merged["key"] = key
        merged["default_price"] = float(spec["price"])
        merged["default_unit"] = spec["unit"]
        merged["price_source"] = "default"
        if key in ov_items and isinstance(ov_items[key], dict):
            user_val = ov_items[key]
            for fld in ("price", "material", "labor", "includes_labor", "unit", "ref_qty", "reviewer", "source", "updated_at", "note"):
                if fld in user_val and user_val[fld] is not None:
                    merged[fld] = user_val[fld]
            merged["price"] = effective_price(merged)
            merged["price_source"] = "your price"
        items[key] = merged

    custom_items = ov.get("custom_items") if isinstance(ov.get("custom_items"), dict) else {}
    for key, spec in custom_items.items():
        if not isinstance(spec, dict):
            continue
        merged = copy.deepcopy(spec)
        merged["key"] = key
        merged["default_price"] = None
        merged["price"] = effective_price(merged)
        merged["price_source"] = "your price"
        merged["custom"] = True
        items[key] = merged

    deal: dict[str, dict[str, Any]] = {}
    ov_deal = ov.get("deal_defaults") if isinstance(ov.get("deal_defaults"), dict) else {}
    for key, spec in base["deal_defaults"].items():
        merged = copy.deepcopy(spec)
        merged["key"] = key
        merged["default_price"] = float(spec["price"])
        merged["price_source"] = "default"
        if key in ov_deal and isinstance(ov_deal[key], dict):
            for fld in ("price", "reviewer", "source", "updated_at", "note"):
                if fld in ov_deal[key] and ov_deal[key][fld] is not None:
                    merged[fld] = ov_deal[key][fld]
            merged["price_source"] = "your price"
        deal[key] = merged

    tiers: dict[str, dict[str, Any]] = {}
    ov_tiers = ov.get("tiers") if isinstance(ov.get("tiers"), dict) else {}
    ref_sqft = max(float(ref.get("sqft") or 1500), 1.0)
    for tkey, tspec in base["tiers"].items():
        tmerged = copy.deepcopy(tspec)
        ov_t = ov_tiers.get(tkey) if isinstance(ov_tiers.get(tkey), dict) else {}
        if isinstance(ov_t.get("items"), list) and ov_t["items"]:
            tmerged["items"] = [str(k) for k in ov_t["items"] if str(k) in items]
        explicit_psf = ov_t.get("per_sqft")
        any_item_custom = any(
            items.get(k, {}).get("price_source") == "your price" for k in tmerged["items"]
        )
        if explicit_psf is not None:
            tmerged["per_sqft"] = round(float(explicit_psf), 2)
            tmerged["price_source"] = "your price"
        elif ov_t.get("items") or any_item_custom:
            total = 0.0
            for k in tmerged["items"]:
                it = items.get(k)
                if not it:
                    continue
                qty = float(it.get("ref_qty") or 1.0)
                total += effective_price(it) * qty
            tmerged["per_sqft"] = round(total / ref_sqft, 2)
            tmerged["price_source"] = "your price"
        else:
            tmerged["per_sqft"] = float(tspec["default_per_sqft"])
            tmerged["price_source"] = "default"
        tiers[tkey] = tmerged

    return {
        "version": base["version"],
        "revision": revision(ov),
        "reference_house": ref,
        "categories": list(base["categories"]),
        "items": items,
        "deal_defaults": deal,
        "tiers": tiers,
        "calibrated": is_calibrated(ov),
        "interview_completed": bool(ov.get("interview_completed")),
        "interview_skipped": bool(ov.get("interview_skipped")),
        "interview_needed": interview_needed(ov),
    }


def snapshot(book: dict[str, Any]) -> dict[str, Any]:
    """Compact snapshot of exact prices used for an estimate (immutable record)."""
    return {
        "captured_at": _now_iso(),
        "revision": book.get("revision"),
        "calibrated": bool(book.get("calibrated")),
        "reference_house": copy.deepcopy(book.get("reference_house")),
        "tiers": {
            k: {"per_sqft": v["per_sqft"], "price_source": v["price_source"]}
            for k, v in book.get("tiers", {}).items()
        },
        "deal_defaults": {
            k: {"price": v["price"], "price_source": v["price_source"]}
            for k, v in book.get("deal_defaults", {}).items()
        },
        "overridden_items": {
            k: {
                "price": v["price"],
                "unit": v["unit"],
                "includes_labor": v.get("includes_labor", True),
                "material": v.get("material"),
                "labor": v.get("labor"),
            }
            for k, v in book.get("items", {}).items()
            if v.get("price_source") == "your price"
        },
    }


def show_price_book(overrides: dict[str, Any] | None = None, *, category: str | None = None) -> dict[str, Any]:
    book = merge_price_book(overrides)
    items = book["items"]
    if category:
        cat = category.strip().lower()
        items = {k: v for k, v in items.items() if v.get("category") == cat}
    return {
        "ok": True,
        "revision": book["revision"],
        "calibrated": book["calibrated"],
        "interview_needed": book["interview_needed"],
        "reference_house": book["reference_house"],
        "tiers": {
            k: {
                "label": v["label"],
                "per_sqft": v["per_sqft"],
                "default_per_sqft": v["default_per_sqft"],
                "price_source": v["price_source"],
                "items": v["items"],
            }
            for k, v in book["tiers"].items()
        },
        "deal_defaults": {
            k: {
                "label": v["label"],
                "price": v["price"],
                "default_price": v["default_price"],
                "unit": v["unit"],
                "price_source": v["price_source"],
            }
            for k, v in book["deal_defaults"].items()
        },
        "categories": book["categories"],
        "item_count": len(items),
        "overridden_count": sum(1 for v in items.values() if v.get("price_source") == "your price"),
        "items": {
            k: {
                "category": v.get("category"),
                "label": v.get("label"),
                "unit": v.get("unit"),
                "price": v.get("price"),
                "default_price": v.get("default_price"),
                "includes_labor": v.get("includes_labor", True),
                "material": v.get("material"),
                "labor": v.get("labor"),
                "price_source": v.get("price_source"),
            }
            for k, v in items.items()
        },
    }


def _question_for_item(item: dict[str, Any], ref: dict[str, Any]) -> str:
    label = item["label"]
    unit = item["unit"]
    default = item["price"]
    if unit == "flat":
        return (
            f"{label}: what does this cost installed on a {ref['beds']}bd/{ref['baths']}ba "
            f"{ref['sqft']} sqft house? (default ${default:,.0f} — does that include labor?)"
        )
    if unit == "per_sqft":
        return f"{label}: what is your $/sqft? (default ${default:,.2f}/sqft — material+labor or split?)"
    if unit == "per_lf":
        return f"{label}: what is your $/linear ft? (default ${default:,.2f}/LF — material+labor or split?)"
    if unit == "per_unit":
        return f"{label}: what is your cost each? (default ${default:,.2f} ea — material+labor or split?)"
    return f"{label}: default {default}"


def build_interview_step(
    overrides: dict[str, Any] | None = None,
    *,
    category: str | None = None,
) -> dict[str, Any]:
    """Return the next unanswered interview section (one category at a time)."""
    book = merge_price_book(overrides)
    step = _interview_step(book, category)
    if step.get("ok"):
        step["revision"] = book["revision"]
    return step


def _interview_step(book: dict[str, Any], category: str | None) -> dict[str, Any]:
    ref = book["reference_house"]
    sections = ["deal_defaults", *book["categories"], "tiers"]

    target = category.strip().lower() if category else None
    if target is None:
        for sec in sections:
            if sec == "deal_defaults":
                if any(v["price_source"] == "default" for v in book["deal_defaults"].values()):
                    target = sec
                    break
            elif sec == "tiers":
                if any(v["price_source"] == "default" for v in book["tiers"].values()):
                    target = sec
                    break
            else:
                sec_items = [v for v in book["items"].values() if v.get("category") == sec]
                if sec_items and all(v["price_source"] == "default" for v in sec_items):
                    target = sec
                    break
        if target is None:
            target = "tiers"

    if target == "deal_defaults":
        qs = [
            {
                "key": k,
                "label": v["label"],
                "unit": v["unit"],
                "current": v["price"],
                "source": v["price_source"],
            }
            for k, v in book["deal_defaults"].items()
        ]
        return {
            "ok": True,
            "section": "deal_defaults",
            "title": "Holding, Closing & Deal Defaults",
            "remaining_sections": [s for s in sections if s != target],
            "questions": qs,
        }

    if target == "tiers":
        return {
            "ok": True,
            "section": "tiers",
            "title": "Light / Medium / Heavy Tier Definitions",
            "reference_house": ref,
            "prompt": (
                "Which repair items count as Light (lipstick), Medium, and Heavy (full gut) for you? "
                "We sum those items on the 3/2 1,500 sqft reference house ÷ 1,500 to set your $/sqft. "
                "CapEx always stays separate."
            ),
            "tiers": book["tiers"],
        }

    sec_items = [v for v in book["items"].values() if v.get("category") == target]
    if not sec_items:
        return {"ok": False, "error": f"Unknown category '{target}'. Valid: {', '.join(sections)}"}

    return {
        "ok": True,
        "section": target,
        "title": target.replace("_", " ").title(),
        "reference_house": ref,
        "remaining_sections": [s for s in sections if s != target],
        "questions": [
            {
                "key": it["key"],
                "label": it["label"],
                "unit": it["unit"],
                "current": it["price"],
                "source": it["price_source"],
                "question": _question_for_item(it, ref),
            }
            for it in sec_items
        ],
    }


def plan_set_items(
    overrides: dict[str, Any] | None,
    updates: list[dict[str, Any]],
    *,
    reviewer: str = "operator",
    source: str = "interview",
    force_outlier: bool = False,
) -> dict[str, Any]:
    """Validate and preview item/deal price updates. Returns `next_overrides` to persist on commit."""
    if not updates or not isinstance(updates, list):
        return {"ok": False, "error": "Pass a non-empty list of updates."}

    base = load_defaults()
    next_ov = copy.deepcopy(overrides) if isinstance(overrides, dict) else {}
    next_ov.setdefault("items", {})
    next_ov.setdefault("custom_items", {})
    next_ov.setdefault("deal_defaults", {})
    next_ov.setdefault("history", [])

    changes: list[dict[str, Any]] = []
    outliers: list[dict[str, Any]] = []
    now = _now_iso()

    for raw in updates:
        if not isinstance(raw, dict):
            return {"ok": False, "error": "Each update must be an object."}
        key = str(raw.get("key") or "").strip().lower()
        if not key:
            return {"ok": False, "error": "Each update requires a `key`."}

        is_deal = key in base["deal_defaults"]
        is_known_item = key in base["items"]
        is_existing_custom = key in next_ov["custom_items"]
        add_custom = bool(raw.get("add_custom"))

        if not (is_deal or is_known_item or is_existing_custom or add_custom):
            return {
                "ok": False,
                "error": f"Unknown price-book key '{key}'. Pass add_custom=true with label, category, and unit to add a new item.",
            }

        mat = raw.get("material")
        lab = raw.get("labor")
        price_val = raw.get("price")
        mat_f = lab_f = None
        try:
            if mat is not None or lab is not None:
                mat_f = _number(0 if mat is None else mat, f"The material price for '{key}'")
                lab_f = _number(0 if lab is None else lab, f"The labor price for '{key}'")
                new_price = _number(round(mat_f + lab_f, 4), f"The price for '{key}'")
            else:
                new_price = _number(price_val, f"The price for '{key}'")
            ref_qty = None if raw.get("ref_qty") is None else _number(
                raw["ref_qty"], f"The reference quantity for '{key}'", above_zero=True)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if is_deal and base["deal_defaults"][key].get("unit") == "pct" and new_price > 1:
            return {"ok": False, "error": f"'{key}' is a percentage written as a decimal. Enter 80% as 0.8."}

        if raw.get("unit") is not None and raw["unit"] not in VALID_UNITS:
            return {"ok": False, "error": f"Invalid unit '{raw['unit']}' for '{key}'. Use one of {VALID_UNITS}."}

        # 3x / 1/3x sanity guard against shipped default
        default_price = None
        if is_deal:
            default_price = float(base["deal_defaults"][key]["price"])
        elif is_known_item:
            default_price = float(base["items"][key]["price"])

        if default_price and default_price > 0 and not force_outlier:
            ratio = new_price / default_price
            if ratio > 3.0 or ratio < (1.0 / 3.0):
                outliers.append(
                    {
                        "key": key,
                        "new_price": new_price,
                        "default_price": default_price,
                        "ratio": round(ratio, 2),
                    }
                )
                continue

        if is_deal:
            old_price = float(
                next_ov["deal_defaults"].get(key, {}).get("price", base["deal_defaults"][key]["price"])
            )
            entry = {
                "price": new_price,
                "reviewer": reviewer,
                "source": source,
                "updated_at": now,
            }
            if raw.get("note"):
                entry["note"] = str(raw["note"])
            next_ov["deal_defaults"][key] = entry
        elif is_known_item:
            old_price = float(
                next_ov["items"].get(key, {}).get("price", base["items"][key]["price"])
            )
            entry = {
                "price": new_price,
                "includes_labor": bool(raw.get("includes_labor", True)),
                "reviewer": reviewer,
                "source": source,
                "updated_at": now,
            }
            if mat_f is not None or lab_f is not None:
                entry["material"] = mat_f
                entry["labor"] = lab_f
                entry["includes_labor"] = (lab_f or 0.0) > 0
            if raw.get("unit") in VALID_UNITS:
                entry["unit"] = raw["unit"]
            if ref_qty is not None:
                entry["ref_qty"] = ref_qty
            if raw.get("note"):
                entry["note"] = str(raw["note"])
            next_ov["items"][key] = entry
        else:
            # Custom item
            unit = str(raw.get("unit") or next_ov["custom_items"].get(key, {}).get("unit") or "flat")
            if unit not in VALID_UNITS:
                return {"ok": False, "error": f"Invalid unit '{unit}' for '{key}'. Use one of {VALID_UNITS}."}
            label = str(raw.get("label") or next_ov["custom_items"].get(key, {}).get("label") or key.replace("_", " ").title())
            cat = str(raw.get("category") or next_ov["custom_items"].get(key, {}).get("category") or "demo_site_misc").lower()
            old_price = next_ov["custom_items"].get(key, {}).get("price")
            entry = {
                "label": label,
                "category": cat,
                "unit": unit,
                "price": new_price,
                "includes_labor": bool(raw.get("includes_labor", True)),
                "ref_qty": 1.0 if ref_qty is None else ref_qty,
                "reviewer": reviewer,
                "source": source,
                "updated_at": now,
            }
            if mat_f is not None or lab_f is not None:
                entry["material"] = mat_f
                entry["labor"] = lab_f
                entry["includes_labor"] = (lab_f or 0.0) > 0
            next_ov["custom_items"][key] = entry

        change = {
            "key": key,
            "old_price": old_price,
            "new_price": new_price,
            "reviewer": reviewer,
            "source": source,
            "updated_at": now,
        }
        if ref_qty is not None:
            change["ref_qty"] = ref_qty
        if raw.get("unit") is not None:
            change["unit"] = raw["unit"]
        changes.append(change)
        next_ov["history"].append(change)

    # Keep history bounded
    next_ov["history"] = next_ov["history"][-200:]

    if outliers:
        return {
            "ok": False,
            "needs_outlier_confirm": True,
            "outliers": outliers,
            "error": (
                "One or more prices are >3x or <1/3x the default. "
                "Confirm with the operator and pass force_outlier=true if intended."
            ),
        }

    return {"ok": True, "changes": changes, "next_overrides": next_ov}


def plan_set_tiers(
    overrides: dict[str, Any] | None,
    tier_updates: dict[str, Any],
    *,
    reviewer: str = "operator",
    source: str = "interview",
) -> dict[str, Any]:
    """Update Light / Medium / Heavy tier item lists or explicit $/sqft and preview resulting $/sqft."""
    if not isinstance(tier_updates, dict) or not tier_updates:
        return {"ok": False, "error": "Pass tier_updates object with lipstick / medium / full_gut."}
    next_ov = copy.deepcopy(overrides) if isinstance(overrides, dict) else {}
    next_ov.setdefault("tiers", {})
    book_before = merge_price_book(overrides)
    valid_items = set(book_before["items"].keys())
    now = _now_iso()

    for tkey, spec in tier_updates.items():
        if tkey not in ("lipstick", "medium", "full_gut"):
            return {"ok": False, "error": f"Unknown tier '{tkey}'. Use lipstick, medium, or full_gut."}
        if not isinstance(spec, dict):
            return {"ok": False, "error": f"Tier '{tkey}' must be an object."}
        entry = dict(next_ov["tiers"].get(tkey) or {})
        if "items" in spec:
            if not isinstance(spec["items"], list):
                return {"ok": False, "error": f"Tier '{tkey}.items' must be a list of item keys."}
            bad = [k for k in spec["items"] if str(k) not in valid_items]
            if bad:
                return {"ok": False, "error": f"Unknown item keys in '{tkey}': {', '.join(bad)}"}
            entry["items"] = [str(k) for k in spec["items"]]
            entry.pop("per_sqft", None)
        if spec.get("per_sqft") is not None:
            try:
                entry["per_sqft"] = _number(spec["per_sqft"], f"The $/sqft for '{tkey}'", above_zero=True)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        entry["reviewer"] = reviewer
        entry["source"] = source
        entry["updated_at"] = now
        next_ov["tiers"][tkey] = entry

    book_after = merge_price_book(next_ov)
    preview = {
        k: {
            "old_per_sqft": book_before["tiers"][k]["per_sqft"],
            "new_per_sqft": book_after["tiers"][k]["per_sqft"],
            "items": book_after["tiers"][k]["items"],
        }
        for k in ("lipstick", "medium", "full_gut")
    }
    return {"ok": True, "preview": preview, "next_overrides": next_ov}


def plan_reset(overrides: dict[str, Any] | None, keys: list[str] | str) -> dict[str, Any]:
    """Reset specific keys or 'all' back to shipped defaults."""
    next_ov = copy.deepcopy(overrides) if isinstance(overrides, dict) else {}
    if keys == "all" or (isinstance(keys, list) and "all" in keys):
        return {"ok": True, "reset": "all", "next_overrides": {}}
    if not isinstance(keys, list) or not keys:
        return {"ok": False, "error": "Pass a list of keys to reset, or 'all'."}
    removed: list[str] = []
    for k in keys:
        ks = str(k).strip().lower()
        for bucket in ("items", "custom_items", "deal_defaults", "tiers"):
            if isinstance(next_ov.get(bucket), dict) and ks in next_ov[bucket]:
                del next_ov[bucket][ks]
                removed.append(ks)
    return {"ok": True, "reset": removed, "next_overrides": next_ov}
