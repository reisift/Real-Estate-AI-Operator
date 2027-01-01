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

try:
    import address_match
except ImportError:
    from clients import address_match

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
# Used only when a rehab result carries no price-book terms (results saved before the price book).
DEFAULT_TERMS = {"arv_pct": ARV_PCT, "wholesale_fee": WHOLESALE_FEE, "sell_closing_pct": SELL_PCT,
                 "buy_closing_pct": BUY_PCT, "monthly_carrying": CARRY_MONTH, "interest_rate_apr": APR}


def max_offer(arv: float, rehab_total: float, terms: dict) -> int:
    """MAO = ARV × ARV% − rehab − wholesale fee. Rehab, its note, underwrite and the PDF all use this."""
    return round(float(arv) * float(terms["arv_pct"]) - float(rehab_total) - float(terms["wholesale_fee"]))


def percent(value: float) -> str:
    return f"{float(value) * 100:.4g}%"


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
    """The property the run resolved to. The address that was asked for is never evidence."""
    subject = entry.get("subject")
    if isinstance(subject, dict):
        for field in ("formatted", "label", "address"):
            value = str(subject.get(field) or "").strip()
            if value:
                return value
    return ""


def entry_crm_id(entry: dict) -> str:
    if not isinstance(entry, dict):
        return ""
    subject = entry.get("subject") if isinstance(entry.get("subject"), dict) else {}
    return str(entry.get("crm_uuid") or subject.get("crm_uuid") or "").strip()


def subject_check(address: str, entry: dict, *, property_id: str | None = None) -> str:
    """'match', 'conflict' or 'unknown' for a comps or rehab result against the requested address."""
    if not isinstance(entry, dict) or not normalize_address(address):
        return "unknown"
    cached_id = entry_crm_id(entry)
    if property_id and cached_id and cached_id != str(property_id):
        return "conflict"
    subject = entry.get("subject") if isinstance(entry.get("subject"), dict) else {}
    return address_match.compare(address, _subject_address(entry), subject)


def subject_matches(address: str, entry: dict, *, property_id: str | None = None) -> bool:
    return subject_check(address, entry, property_id=property_id) == "match"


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
    """Keep a successful comps or rehab result for this address. A failed run, or one that resolved
    to a different or unconfirmed property, is never cached."""
    if not isinstance(result, dict) or result.get("ok") is False or not address:
        return
    if not subject_matches(address, result, property_id=property_id):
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


def offer(comps: dict, rehab: dict, *, arv: float | None = None, fee: float | None = None,
          profit_pct: float = PROFIT_PCT) -> dict:
    """Rough MAO and the full flipper picture, on the same price-book terms as the rehab."""
    terms = {**DEFAULT_TERMS, **(rehab.get("deal_terms") or {})}
    if fee is not None:
        terms["wholesale_fee"] = fee
    fee = float(terms["wholesale_fee"])
    sell_pct, buy_pct = float(terms["sell_closing_pct"]), float(terms["buy_closing_pct"])
    apr, carry_month = float(terms["interest_rate_apr"]), float(terms["monthly_carrying"])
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
        "arv_pct": float(terms["arv_pct"]),
        "contingency_pct": terms.get("contingency_pct", scenario.get("contingency_pct")),
        "price_revision": rehab.get("price_revision"),
        "flags": [],
    }
    if not arv:
        out["flags"].append("No ARV: comps found no flip resales and SiftMap had no estimate. No offer math.")
        return out
    if arv_source == "estimate":
        out["flags"].append("ARV is the SiftMap estimated value, not a verified after-repair value.")
    out["rough_mao"] = max_offer(arv, rehab_total, terms)
    if rehab_all_capex is not None:
        out["rough_mao_all_capex"] = max_offer(arv, rehab_all_capex, terms)
    dom = _num(out["dom_days"])
    market = round(dom / 30, 1) if dom else DEFAULT_MARKET_MONTHS
    if not dom:
        out["flags"].append(f"No days on market from comps; assumed {DEFAULT_MARKET_MONTHS} months to sell.")
    months = REHAB_MONTHS.get(tier, 2) + market + CLOSE_MONTHS
    rate = apr * months / 12
    carry = carry_month * months
    sell = arv * sell_pct
    profit = arv * profit_pct
    flipper_max = (arv - sell - profit - rehab_total * (1 + rate + POINTS) - carry) / (1 + buy_pct + rate + POINTS)
    flipper_max = max(0.0, flipper_max)
    out["full"] = {
        "months": months,
        "rehab_months": REHAB_MONTHS.get(tier, 2),
        "market_months": market,
        "carry": round(carry),
        "interest": round((flipper_max + rehab_total) * rate),
        "points": round((flipper_max + rehab_total) * POINTS),
        "buy_closing": round(flipper_max * buy_pct),
        "sell_costs": round(sell),
        "profit": round(profit),
        "flipper_max": round(flipper_max),
        "wholesale_mao": round(flipper_max - fee),
        "assumptions": (
            f"Sell {percent(sell_pct)} of ARV, buy {percent(buy_pct)} of price, {percent(apr)} APR + {percent(POINTS)} "
            f"points on price and rehab, ${carry_month:,.0f}/mo carrying, flipper profit {percent(profit_pct)} of ARV."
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
    capex = f", {_money(numbers['capex_add_on'])} CapEx already included" if numbers.get("capex_add_on") else ""
    if numbers.get("contingency_pct") is not None:
        capex += f", {percent(numbers['contingency_pct'])} contingency on the interior"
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
        lines.append(f"Rough MAO {_money(numbers['rough_mao'])} (ARV x {percent(numbers['arv_pct'])} - rehab - {_money(numbers['fee'])} fee).")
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
    if rehab.get("scenarios"):
        buffer = (f" with {percent(numbers['contingency_pct'])} contingency" if numbers.get("contingency_pct") is not None else "")
        para(f"These are the interior only{buffer}. " + (
            "The CapEx below is not in them. It is added once, in the rehab used in the offer."
            if numbers.get("capex_add_on") else "No CapEx is in them or in the offer."))
    if numbers.get("capex_add_on"):
        row("CapEx add-on", _money(numbers["capex_add_on"]))
    row("Rehab used in the offer", _money(numbers["rehab_total"]), bold=True)

    heading("Offer math")
    if numbers.get("rough_mao") is not None:
        row(f"Rough MAO: ARV x {percent(numbers['arv_pct'])} - rehab - fee", _money(numbers["rough_mao"]), bold=True)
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
    caveats.append("Rough MAO leaves out holding, financing and closing. The full MAO uses the costs "
                   "listed under Offer math; replace any that aren't yours.")
    caveats.append("Walk the property and write a real scope of work. A person states the offer.")
    for caveat in caveats:
        para(f"- {caveat}")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path
