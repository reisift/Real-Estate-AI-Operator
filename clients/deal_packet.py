"""One address's underwrite: cached comps and rehab, offer math, the board note, and the PDF.

Comps and rehab save here when they run on their own, so an underwrite right after
does not pull them again. Defaults follow brain/datasift/methodology-offer-math.md.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CACHE = REPO / ".cache" / "deal-packets"
TTL_SEC = 6 * 60 * 60

ARV_PCT = 0.70
WHOLESALE_FEE = 15_000
SELL_PCT = 0.09
BUY_PCT = 0.02
PROFIT_PCT = 0.20
APR = 0.12
POINTS = 0.02
CARRY_MONTH = 400
CLOSE_MONTHS = 1
DEFAULT_MARKET_MONTHS = 2
REHAB_MONTHS = {"lipstick": 1, "medium": 2, "full_gut": 4}
TIER_TAG = {"lipstick": "UW-LIPSTICK", "medium": "UW-MEDIUM", "full_gut": "UW-FULL-GUT"}


def normalize_address(address: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(address or "").casefold()).split())


def key(address: str, *, property_id: str | None = None) -> str:
    if property_id:
        clean_id = re.sub(r"[^a-z0-9]+", "-", str(property_id).casefold()).strip("-")
        if clean_id:
            return f"id-{clean_id}"
    full = re.sub(r"[^a-z0-9]+", "-", str(address or "").casefold()).strip("-")
    if not full:
        return "x"
    if len(full) > 120:
        import hashlib
        return f"{full[:96]}-{hashlib.sha1(full.encode()).hexdigest()[:12]}"
    return full


def _path(address: str, *, property_id: str | None = None) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE / f"{key(address, property_id=property_id)}.json"


def _subject_address(entry: dict) -> str:
    saved = str(entry.get("saved_address") or "").strip()
    if saved:
        return saved
    subject = entry.get("subject")
    if isinstance(subject, dict):
        formatted = str(subject.get("formatted") or subject.get("address") or "").strip()
        if formatted:
            return formatted
    return ""


def subject_matches(address: str, entry: dict, *, property_id: str | None = None) -> bool:
    if not isinstance(entry, dict):
        return False
    if property_id:
        cached_id = entry.get("crm_uuid") or (entry.get("subject") or {}).get("crm_uuid")
        if cached_id and str(cached_id) != str(property_id):
            return False
    req_norm = normalize_address(address)
    if not req_norm:
        return False
    cached_addr = _subject_address(entry)
    if not cached_addr:
        return False
    if normalize_address(cached_addr) == req_norm:
        return True
    subject = entry.get("subject") if isinstance(entry.get("subject"), dict) else {}
    req_parts = [normalize_address(p) for p in str(address or "").split(",") if normalize_address(p)]
    cached_parts = [normalize_address(p) for p in cached_addr.split(",") if normalize_address(p)]
    if not req_parts or not cached_parts or req_parts[0] != cached_parts[0]:
        return False
    if len(req_parts) > 1 and len(cached_parts) > 1 and req_parts != cached_parts:
        return False
    for field in ("zip", "state", "city", "unit"):
        val = normalize_address(str(subject.get(field) or ""))
        if val and len(req_parts) > 1 and not re.search(rf"\b{re.escape(val)}\b", req_norm):
            return False
    return len(req_parts) == 1 and len(cached_parts) == 1


def load(address: str, *, property_id: str | None = None) -> dict:
    try:
        data = json.loads(_path(address, property_id=property_id).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        k: v for k, v in data.items()
        if isinstance(v, dict)
        and time.time() - float(v.get("saved_at") or 0) <= TTL_SEC
        and subject_matches(address, v, property_id=property_id)
    }


def save(address: str, part: str, result: dict, *, property_id: str | None = None) -> None:
    """Keep a successful comps or rehab result for this address. A failed run is never cached."""
    if not isinstance(result, dict) or result.get("ok") is False or not address:
        return
    data = load(address, property_id=property_id)
    clean = {k: v for k, v in result.items() if not k.startswith("_") and k not in ("note_write",)}
    data[part] = {**clean, "saved_address": address, "saved_at": time.time()}
    _path(address, property_id=property_id).write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _anchor(bucket) -> float | None:
    return _num(bucket.get("anchor_value")) if isinstance(bucket, dict) else None


def offer(comps: dict, rehab: dict, *, arv: float | None = None, fee: float = WHOLESALE_FEE,
          profit_pct: float = PROFIT_PCT) -> dict:
    """Rough MAO (70% rule) and the full flipper picture with holding, financing and closing."""
    subject = comps.get("subject") or {}
    arv_source = "operator"
    if not _num(arv):
        arv = _anchor(comps.get("arv"))
        arv_source = "comps"
    if not _num(arv):
        arv = _num(subject.get("estimated_value")) or _num((rehab.get("subject") or {}).get("estimated_value"))
        arv_source = "estimate"
    tier = rehab.get("recommended") or "medium"
    interior = _num(rehab.get("recommended_buffered")) or 0
    rehab_total = _num(rehab.get("interior_plus_capex_add_on")) or interior
    capex = round(rehab_total - interior) if interior else 0
    scenario = next((s for s in (rehab.get("scenarios") or []) if s.get("scenario") == tier), None) or {}
    capex_all = round(_num((rehab.get("capex_costs") or {}).get("catalog_total")) or 0)
    rehab_all_capex = round((interior or rehab_total) + capex_all) if capex_all else None
    out = {
        "arv": round(arv) if arv else None,
        "arv_source": arv_source,
        "as_is": _anchor(comps.get("as_is")),
        "wholesale_anchor": _anchor(comps.get("wholesale")),
        "comp_count": comps.get("usable_count"),
        "dom_days": (comps.get("dom") or {}).get("avg_days_on_market"),
        "rehab_tier": tier,
        "rehab_note": str(scenario.get("note") or "").strip() or None,
        "rehab_total": round(rehab_total),
        "capex_add_on": max(0, capex),
        "capex_all": capex_all or None,
        "rehab_all_capex": rehab_all_capex,
        "fee": round(fee),
        "flags": [],
    }
    if not arv:
        out["flags"].append("No ARV: comps found no flip resales and SiftMap had no estimate. No offer math.")
        return out
    if arv_source == "estimate":
        out["flags"].append("ARV is the SiftMap estimated value, not a verified after-repair value.")
    out["rough_mao"] = round(arv * ARV_PCT - rehab_total - fee)
    if rehab_all_capex is not None:
        out["rough_mao_all_capex"] = round(arv * ARV_PCT - rehab_all_capex - fee)
    dom = _num(out["dom_days"])
    market = round(dom / 30, 1) if dom else DEFAULT_MARKET_MONTHS
    if not dom:
        out["flags"].append(f"No days on market from comps; assumed {DEFAULT_MARKET_MONTHS} months to sell.")
    months = REHAB_MONTHS.get(tier, 2) + market + CLOSE_MONTHS
    rate = APR * months / 12
    carry = CARRY_MONTH * months
    sell = arv * SELL_PCT
    profit = arv * profit_pct
    flipper_max = (arv - sell - profit - rehab_total * (1 + rate + POINTS) - carry) / (1 + BUY_PCT + rate + POINTS)
    flipper_max = max(0.0, flipper_max)
    out["full"] = {
        "months": months,
        "rehab_months": REHAB_MONTHS.get(tier, 2),
        "market_months": market,
        "carry": round(carry),
        "interest": round((flipper_max + rehab_total) * rate),
        "points": round((flipper_max + rehab_total) * POINTS),
        "buy_closing": round(flipper_max * BUY_PCT),
        "sell_costs": round(sell),
        "profit": round(profit),
        "flipper_max": round(flipper_max),
        "wholesale_mao": round(flipper_max - fee),
        "assumptions": (
            f"Sell {SELL_PCT:.0%} of ARV, buy {BUY_PCT:.0%} of price, {APR:.0%} APR + {POINTS:.0%} points on price "
            f"and rehab, ${CARRY_MONTH}/mo carrying, flipper profit {profit_pct:.0%} of ARV."
        ),
    }
    wholesale = out["wholesale_anchor"]
    if wholesale and out["full"]["wholesale_mao"] > wholesale * 1.1:
        out["flags"].append("The full MAO sits more than 10% above what flippers recently paid. Recheck ARV and rehab.")
    return out


def _money(value) -> str:
    return f"${value:,.0f}" if isinstance(value, (int, float)) else "n/a"


def tags(mode: str, numbers: dict) -> list[str]:
    if mode != "full":
        return ["QUICK-SCREEN"]
    return ["UNDERWRITTEN", TIER_TAG.get(numbers.get("rehab_tier") or "", "UW-MEDIUM")]


def note(address: str, mode: str, numbers: dict, buyers: dict | None, *, agent: str = "Roma",
         pdf_name: str | None = None) -> str:
    arv_from = {"comps": "comps", "estimate": "SiftMap estimate", "operator": "your number"}[numbers["arv_source"]]
    lines = [f"{'Underwrite' if mode == 'full' else 'Quick screen'}: {address}"]
    lines.append(
        f"ARV {_money(numbers.get('arv'))} ({arv_from}). As-is {_money(numbers.get('as_is'))}. "
        f"Flippers paid {_money(numbers.get('wholesale_anchor'))}."
    )
    capex = f", with {_money(numbers['capex_add_on'])} CapEx" if numbers.get("capex_add_on") else ""
    assumes = f" ({numbers['rehab_note']})" if numbers.get("rehab_note") else ""
    lines.append(f"Rehab: {numbers['rehab_tier'].replace('_', ' ')} {_money(numbers['rehab_total'])}{capex}{assumes}.")
    if numbers.get("rehab_all_capex") is not None:
        worst_mao = (f", Rough MAO {_money(numbers['rough_mao_all_capex'])}"
                     if numbers.get("rough_mao_all_capex") is not None else "")
        lines.append(
            f"If all CapEx needs replaced (+{_money(numbers['capex_all'])} for roof, HVAC, water heater, "
            f"plumbing, electrical, junk): rehab {_money(numbers['rehab_all_capex'])}{worst_mao}."
        )
    if numbers.get("rough_mao") is not None:
        lines.append(f"Rough MAO {_money(numbers['rough_mao'])} (ARV x 70% - rehab - {_money(numbers['fee'])} fee).")
    full = numbers.get("full")
    if mode == "full" and full:
        lines.append(
            f"Full MAO {_money(full['wholesale_mao'])}. Flipper max {_money(full['flipper_max'])} "
            f"over {full['months']:g} months with holding, financing and closing."
        )
    if mode == "full" and buyers and buyers.get("buyers"):
        top = ", ".join(b["entity"] + (" (bought a comp)" if b.get("bought_comp") else "") for b in buyers["buyers"][:3])
        lines.append(f"Top buyers nearby: {top}.")
    for flag in numbers.get("flags") or []:
        lines.append(flag)
    if mode != "full":
        lines.append("Rough MAO leaves out holding, financing and closing costs. Walk it and scope it before offering.")
    elif pdf_name:
        lines.append(f"Report: {pdf_name} on Documents.")
    lines.append(f"- {agent}")
    return "\n".join(lines)


_LATIN = str.maketrans({"\u2014": "-", "\u2013": "-", "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
                        "\u00d7": "x", "\u2248": "~", "\u2026": "...", "\u2022": "-"})


def _text(value) -> str:
    return str(value if value is not None else "").translate(_LATIN).encode("latin-1", "replace").decode("latin-1")


def render_pdf(path: Path, *, address: str, mode: str, numbers: dict, comps: dict, rehab: dict,
               buyers: dict | None, agent: str = "Roma") -> Path:
    from fpdf import FPDF

    pdf = FPDF(format="Letter")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin

    def heading(text: str) -> None:
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(width, 7, _text(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_draw_color(180, 180, 180)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + width, pdf.get_y())
        pdf.ln(1)

    def row(label: str, value, bold: bool = False) -> None:
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(width * 0.55, 6, _text(label))
        pdf.set_font("Helvetica", "B" if bold else "", 10)
        pdf.cell(width * 0.45, 6, _text(value), align="R", new_x="LMARGIN", new_y="NEXT")

    def para(text: str, size: int = 9) -> None:
        pdf.set_font("Helvetica", "", size)
        pdf.multi_cell(width, 5, _text(text), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(width, 8, _text(f"{'Underwriting report' if mode == 'full' else 'Quick screen'}: {address}"),
                   new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(width, 5, _text(f"{date.today().isoformat()} | Prepared by {agent} from DataSift SiftMap"),
             new_x="LMARGIN", new_y="NEXT")

    subject = comps.get("subject") or rehab.get("subject") or {}
    heading("Subject")
    for label, value in (
        ("Living sqft", subject.get("gla")), ("Beds / baths", f"{subject.get('beds') or '?'} / {subject.get('baths') or '?'}"),
        ("Year built", subject.get("year_built")), ("Neighborhood", subject.get("neighborhood")),
        ("ZIP / county", f"{subject.get('zip') or '?'} / {subject.get('county') or '?'}"),
    ):
        if value not in (None, "", "? / ?"):
            row(label, value)

    heading("Values")
    arv_from = {"comps": "flip resales", "estimate": "SiftMap estimate", "operator": "operator"}[numbers["arv_source"]]
    row(f"ARV ({arv_from})", _money(numbers.get("arv")), bold=True)
    row("As-is", _money(numbers.get("as_is")))
    row("What flippers paid (wholesale anchor)", _money(numbers.get("wholesale_anchor")))
    if numbers.get("comp_count") is not None:
        row("Usable comp properties", numbers["comp_count"])
    if numbers.get("dom_days"):
        row("Average days on market", f"{numbers['dom_days']:g}")

    heading("Rehab")
    for scenario in rehab.get("scenarios") or []:
        pick = " (recommended)" if scenario.get("scenario") == numbers["rehab_tier"] else ""
        row(f"{str(scenario.get('scenario')).replace('_', ' ').title()}{pick}", _money(scenario.get("buffered")))
    if numbers.get("capex_add_on"):
        row("CapEx the record flagged", _money(numbers["capex_add_on"]))
    row("Rehab used in the offer", _money(numbers["rehab_total"]), bold=True)

    heading("Offer math")
    if numbers.get("rough_mao") is not None:
        row("Rough MAO: ARV x 70% - rehab - fee", _money(numbers["rough_mao"]), bold=True)
    full = numbers.get("full")
    if full:
        row(f"Hold: {full['rehab_months']} rehab + {full['market_months']:g} market + 1 closing months", f"{full['months']:g} months")
        row("Selling costs", _money(full["sell_costs"]))
        row("Flipper profit", _money(full["profit"]))
        row("Carrying", _money(full["carry"]))
        row("Interest", _money(full["interest"]))
        row("Points", _money(full["points"]))
        row("Buying costs", _money(full["buy_closing"]))
        row("Flipper max purchase", _money(full["flipper_max"]))
        row(f"Full MAO (minus {_money(numbers['fee'])} fee)", _money(full["wholesale_mao"]), bold=True)
        para(full["assumptions"])

    if buyers and buyers.get("buyers"):
        heading(f"Buyers in {buyers['zip']} ({buyers.get('window')})" if buyers.get("zip") else "Buyers of the comps")
        if any(b.get("bought_comp") for b in buyers["buyers"]):
            para("* bought one of the comps for this report. Listed first.")
        pdf.set_font("Helvetica", "B", 9)
        cols = (0.38, 0.17, 0.09, 0.1, 0.1, 0.16)
        for title, share in zip(("Buyer", "Strategy", "Buys", "Owns", "Cash", "Last"), cols, strict=True):
            pdf.cell(width * share, 6, title)
        pdf.ln(6)
        pdf.set_font("Helvetica", "", 8)
        for b in buyers["buyers"][:15]:
            cash = f"{round(b['cash_ratio'] * 100)}%" if b.get("cash_ratio") is not None else "-"
            values = (("* " if b.get("bought_comp") else "") + b["entity"][:40], b["primary_strategy"], b["deal_count"], b.get("portfolio_size") or "-",
                      cash, b.get("most_recent") or "-")
            for value, share in zip(values, cols, strict=True):
                pdf.cell(width * share, 5, _text(value))
            pdf.ln(5)

    heading("Read before offering")
    caveats = list(numbers.get("flags") or []) + list((comps.get("caveats") or [])[:4])
    caveats.append("Rough MAO leaves out holding, financing and closing. The full MAO uses default costs; "
                   "replace them with your real numbers.")
    caveats.append("Walk the property and write a real scope of work. A person states the offer.")
    for caveat in caveats:
        para(f"- {caveat}")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path
