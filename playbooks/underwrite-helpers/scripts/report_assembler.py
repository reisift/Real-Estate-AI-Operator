"""
report_assembler.py — bridge from raw skill outputs to the renderer's schema.

Two responsibilities:
  1. flatten_comps_into_deal() — collapses the comping skill's three-bucket
     output (arv_comps / asis_comps / ws_comps) into the flat data["comps"]
     list the HTML/PDF renderer expects.

  2. score_and_rank_buyers_for_subject() — picks the top 10 most-likely buyers
     for the underwriting report. Full 89-entity list still goes to the
     buyers.xlsx workbook for dispositions.

  3. generate_buyers_xlsx() — writes the 3-tab buyer Excel for the dispo team.

The renderer (render_html_report.py) reads:
  data["comps"]   — flat list, each row has comp_type set to "arv"|"as_is"|"wholesale"
  data["buyers"]  — list of buyer dicts (top 10 — see scorer below)

Each comp row needs:
  comp_type, sub_type, address, sale_date, sale_price, gla, year_built,
  days_on_market, ppsf, is_flip, prior_purchase_price, prior_purchase_date,
  prior_purchase_ppsf, distance_miles, source_filter
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus


# ─── 1. COMP FLATTENER ──────────────────────────────────────────────────────────

_COMP_TYPE_FROM_SUB = {
    # ARV
    "Post-Flip LLC":           "arv",
    "Quick-Flip":              "arv",
    "High Owner-Occupant":     "arv",
    "Owner-Updated Resale":    "arv",
    # As-Is
    "Rental Cash":             "as_is",
    "Rental Financed":         "as_is",
    "Low MLS Sale":            "as_is",
    "Retail As-Is Sale":       "as_is",
    "Wholetail Exit":          "as_is",
    "Long-Hold Owner Sale":    "as_is",
    # Wholesale
    "Flip Acquisition":        "wholesale",
    "Wholesale Original Buy":  "wholesale",
    "Wholesale Resale":        "wholesale",
    "Wholetail Acquisition":   "wholesale",
    "BRRR Purchase":           "wholesale",
}


def _normalize_comp_row(row: dict, default_comp_type: str) -> dict:
    """Convert a comping-skill row into the renderer's expected shape.

    The comping skill writes rows like:
      {address, date, price, gla, ppsf, beds, baths, year, sub_type,
       cash, prior_price, prior_date, days_held, flood, ...}

    Renderer expects:
      {address, sale_date, sale_price, gla, ppsf, year_built, days_on_market,
       comp_type, sub_type, is_flip, prior_purchase_price, prior_purchase_date,
       prior_purchase_ppsf, distance_miles, source_filter, financing_type}
    """
    sub_type = row.get("sub_type") or ""
    comp_type = _COMP_TYPE_FROM_SUB.get(sub_type, default_comp_type)

    prior_price = row.get("prior_price")
    prior_date  = row.get("prior_date")
    prior_gla   = row.get("gla")  # same property, same GLA
    prior_ppsf = (
        round(prior_price / prior_gla, 2)
        if (prior_price and prior_gla)
        else None
    )
    is_flip = bool(prior_price) and comp_type == "arv"

    return {
        "address":              row.get("address"),
        "sale_date":            row.get("date") or row.get("sale_date"),
        "sale_price":           row.get("price") or row.get("sale_price"),
        "gla":                  row.get("gla"),
        "ppsf":                 row.get("ppsf"),
        "beds":                 row.get("beds"),
        "baths":                row.get("baths"),
        "year_built":           row.get("year") or row.get("year_built"),
        "days_on_market":       row.get("days_on_market") or row.get("dom"),
        "comp_type":            comp_type,
        "sub_type":             sub_type,
        "is_flip":              is_flip,
        "prior_purchase_price": prior_price,
        "prior_purchase_date":  prior_date,
        "prior_purchase_ppsf":  prior_ppsf,
        "distance_miles":       row.get("distance_miles") or row.get("distance"),
        "source_filter":        row.get("source_filter"),
        "financing_type":       "Cash" if row.get("cash") else (
                                "Financed" if row.get("cash") is False else None),
        "subdivision":          row.get("subdivision"),
        "flood":                row.get("flood"),
        "id":                   row.get("id"),
    }


def flatten_comps_into_deal(deal: dict, comps_payload: dict) -> dict:
    """Take the comping skill's output (with arv_comps/ws_comps/asis_comps)
    and write a flat data["comps"] list onto the deal.

    `comps_payload` shape (from comps_final.json):
      {
        "arv_comps":  [...],
        "ws_comps":   [...],   # or "wholesale_comps"
        "asis_comps": [...],
        ...
      }
    """
    arv_rows  = comps_payload.get("arv_comps", [])
    ws_rows   = comps_payload.get("ws_comps", comps_payload.get("wholesale_comps", []))
    asis_rows = comps_payload.get("asis_comps", [])

    flat = []
    flat += [_normalize_comp_row(r, "arv")       for r in arv_rows]
    flat += [_normalize_comp_row(r, "as_is")     for r in asis_rows]
    flat += [_normalize_comp_row(r, "wholesale") for r in ws_rows]

    # Sort: ARV first (descending price), then As-Is, then Wholesale.
    type_order = {"arv": 0, "as_is": 1, "wholesale": 2}
    flat.sort(key=lambda c: (
        type_order.get(c.get("comp_type"), 9),
        -(c.get("sale_price") or 0),
    ))

    deal["comps"] = flat
    return deal


# ─── 2. BUYER SCORER ────────────────────────────────────────────────────────────

# Scoring weights (tunable — keep here so it's easy to find)
_W_SAME_SUB        = 50  # bought IN subject's exact subdivision
_W_FLIPPER         = 20  # primary strategy is Flipper or Wholetailer
_W_CASH_HEAVY      = 15  # cash ratio ≥ 0.8
_W_BIG_PORTFOLIO   = 10  # portfolio size ≥ 10
_W_RECENT          = 10  # most-recent activity within 90 days
_W_PRICE_BAND      = 5   # median $/sf within ±20% of subject's wholesale anchor
_TOP_N             = 10


def _pct_within(value: float | None, anchor: float | None, tol: float = 0.20) -> bool:
    if not value or not anchor:
        return False
    return abs(value - anchor) / anchor <= tol


def _days_since(date_str: str | None) -> int | None:
    if not date_str:
        return None
    try:
        d = datetime.strptime(str(date_str)[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return (datetime.utcnow() - d).days


def score_buyer_for_subject(
    buyer: dict,
    *,
    subject_subdivision: str | None,
    wholesale_anchor_ppsf: float | None,
) -> tuple[int, dict]:
    """Score one buyer entity. Returns (score, score_components_for_audit)."""
    sub_norm = (subject_subdivision or "").upper().strip()
    score = 0
    parts: dict[str, int] = {}

    # Same-subdivision match — strongest signal
    sub_match = False
    for s in buyer.get("subdivisions") or []:
        if sub_norm and sub_norm in (s or "").upper():
            sub_match = True
            break
    if sub_match:
        score += _W_SAME_SUB
        parts["same_subdivision"] = _W_SAME_SUB

    # Strategy fit — flippers and wholetailers turn product fast
    strat = (buyer.get("primary_strategy") or "").lower()
    if any(k in strat for k in ("flip", "wholetail")):
        score += _W_FLIPPER
        parts["flipper_or_wholetailer"] = _W_FLIPPER

    # Cash-heavy
    if (buyer.get("cash_ratio") or 0) >= 0.8:
        score += _W_CASH_HEAVY
        parts["cash_heavy"] = _W_CASH_HEAVY

    # Portfolio size
    if (buyer.get("portfolio_size") or 0) >= 10:
        score += _W_BIG_PORTFOLIO
        parts["big_portfolio"] = _W_BIG_PORTFOLIO

    # Recency
    days = _days_since(buyer.get("most_recent") or buyer.get("most_recent_date"))
    if days is not None and days <= 90:
        score += _W_RECENT
        parts["recent_activity"] = _W_RECENT

    # Price-band fit
    median_ppsf = buyer.get("median_ppsf")
    if _pct_within(median_ppsf, wholesale_anchor_ppsf, tol=0.20):
        score += _W_PRICE_BAND
        parts["price_band_fit"] = _W_PRICE_BAND

    return score, parts


def score_and_rank_buyers_for_subject(
    buyers: list[dict],
    *,
    subject_subdivision: str | None,
    wholesale_anchor_ppsf: float | None,
    top_n: int = _TOP_N,
) -> list[dict]:
    """Score, sort, return top N. Each buyer gets a 'subject_fit_score' field."""
    scored = []
    for b in buyers:
        s, parts = score_buyer_for_subject(
            b,
            subject_subdivision=subject_subdivision,
            wholesale_anchor_ppsf=wholesale_anchor_ppsf,
        )
        out = dict(b)
        out["subject_fit_score"] = s
        out["subject_fit_components"] = parts
        scored.append(out)

    # Tiebreakers after score: deal_count desc, portfolio desc, recency desc
    def _tiebreak(b):
        days = _days_since(b.get("most_recent") or b.get("most_recent_date")) or 99999
        return (
            -b.get("subject_fit_score", 0),
            -(b.get("deal_count") or 0),
            -(b.get("portfolio_size") or 0),
            days,  # smaller = more recent = better
        )

    scored.sort(key=_tiebreak)
    return scored[:top_n]


# ─── 3. BUYERS.XLSX GENERATOR ───────────────────────────────────────────────────

def _sunbiz_url(entity_name: str) -> str:
    """Build a deep-link to Sunbiz entity-name search (FL only)."""
    if not entity_name:
        return ""
    enc = quote_plus(entity_name)
    return (
        "https://search.sunbiz.org/Inquiry/CorporationSearch/SearchResults"
        f"?inquiryType=EntityName&searchNameOrder={enc}"
    )


def _looks_like_fl_llc(entity: str) -> bool:
    if not entity:
        return False
    up = entity.upper()
    return any(tag in up for tag in (" LLC", " INC", " CORP", " LP", " LLP", " HOLDINGS"))


def generate_buyers_xlsx(
    buyers: list[dict],
    output_path: str | Path,
    *,
    subject_address: str = "",
    subject_subdivision: str = "",
    wholesale_anchor_ppsf: float | None = None,
) -> Path:
    """Write a 3-tab xlsx workbook for the dispositions team.

    Tabs:
      1. Tier 1 — Hot Buyers
      2. Tier 2 / 3 — Warm + Cold
      3. Subject-Subdivision Buyers (anyone who bought in the same sub)
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise ImportError(
            "openpyxl required: pip install openpyxl --break-system-packages"
        )

    output_path = Path(output_path)
    sub_norm = (subject_subdivision or "").upper().strip()

    # Score every buyer (so the workbook can rank within tier)
    scored = []
    for b in buyers:
        s, parts = score_buyer_for_subject(
            b,
            subject_subdivision=subject_subdivision,
            wholesale_anchor_ppsf=wholesale_anchor_ppsf,
        )
        scored.append({**b, "subject_fit_score": s})

    tier1 = sorted(
        [b for b in scored if b.get("tier") == 1],
        key=lambda b: (-b["subject_fit_score"], -(b.get("deal_count") or 0)),
    )
    tier23 = sorted(
        [b for b in scored if b.get("tier") in (2, 3)],
        key=lambda b: (-b["subject_fit_score"], -(b.get("deal_count") or 0)),
    )
    same_sub = []
    for b in scored:
        for s in b.get("subdivisions") or []:
            if sub_norm and sub_norm in (s or "").upper():
                same_sub.append(b)
                break
    same_sub.sort(key=lambda b: (-b["subject_fit_score"], -(b.get("deal_count") or 0)))

    wb = Workbook()
    wb.remove(wb.active)  # drop default

    HEADER_FILL = PatternFill(start_color="2C3E50", end_color="2C3E50", fill_type="solid")
    HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
    SUB_HIT_FILL = PatternFill(start_color="FFF4CC", end_color="FFF4CC", fill_type="solid")

    headers = [
        "Rank", "Score", "Entity", "Tier", "Primary Strategy",
        "Deal Count", "Portfolio Size", "Cash %", "Median $/SF",
        "Price Range", "Most Recent", "Subdivisions Worked",
        "Last Address", "Sunbiz Link", "Notes",
    ]

    def _write_tab(ws_name: str, rows: list[dict]):
        ws = wb.create_sheet(ws_name)
        # Title row
        ws.cell(row=1, column=1, value=ws_name).font = Font(bold=True, size=14, color="2C3E50")
        ws.cell(row=2, column=1, value=f"Subject: {subject_address}  |  Subdivision: {subject_subdivision}  |  WS Anchor: ${wholesale_anchor_ppsf or '—'}/sf")
        ws.cell(row=2, column=1).font = Font(italic=True, size=10, color="7F8C8D")
        # Header row at row 4
        for col_idx, h in enumerate(headers, start=1):
            c = ws.cell(row=4, column=col_idx, value=h)
            c.font = HEADER_FONT
            c.fill = HEADER_FILL
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for i, b in enumerate(rows, start=1):
            r = 4 + i
            entity = b.get("entity", "")
            subs = b.get("subdivisions") or []
            sub_match = any(sub_norm and sub_norm in (s or "").upper() for s in subs)
            addrs = b.get("addresses") or []
            price_range = b.get("price_range")
            pr_str = (
                f"${price_range[0]:,.0f} – ${price_range[1]:,.0f}"
                if (price_range and isinstance(price_range, (list, tuple)) and all(price_range))
                else "—"
            )

            row_vals = [
                i,
                b.get("subject_fit_score", 0),
                entity,
                b.get("tier", "—"),
                b.get("primary_strategy", "—"),
                b.get("deal_count", "—"),
                b.get("portfolio_size", "—"),
                f"{int((b.get('cash_ratio') or 0) * 100)}%",
                f"${b.get('median_ppsf') or 0:.2f}",
                pr_str,
                b.get("most_recent") or b.get("most_recent_date") or "—",
                ", ".join(subs[:3]) if subs else "—",
                addrs[0] if addrs else "—",
                _sunbiz_url(entity) if _looks_like_fl_llc(entity) else "",
                "",
            ]
            for col_idx, val in enumerate(row_vals, start=1):
                c = ws.cell(row=r, column=col_idx, value=val)
                if sub_match:
                    c.fill = SUB_HIT_FILL
                if col_idx == 14 and val:  # Sunbiz link
                    c.hyperlink = val
                    c.font = Font(color="2980B9", underline="single", size=10)
                    c.value = "Sunbiz →"

        # Column widths
        widths = [6, 7, 32, 6, 16, 8, 9, 7, 11, 18, 11, 28, 32, 10, 24]
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.row_dimensions[4].height = 28
        ws.freeze_panes = "A5"

    _write_tab(f"Subject-Subdivision ({len(same_sub)})", same_sub)
    _write_tab(f"Tier 1 — Hot Buyers ({len(tier1)})", tier1)
    _write_tab(f"Tier 2 + Tier 3 ({len(tier23)})", tier23)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


# ─── 4. MASTER ASSEMBLER (call from step6) ──────────────────────────────────────

def assemble_report_inputs(
    deal: dict,
    *,
    comps_payload: dict | None = None,
    full_buyers_payload: dict | None = None,
) -> dict:
    """Convenience wrapper — flatten comps + score buyers in one call.

    Use this at the end of step6/step8 in pipeline.py. After this returns,
    deal["comps"] and deal["buyers"] are renderer-ready, and deal["buyers_full"]
    holds the entire 89-entity list for the xlsx generator.
    """
    if comps_payload:
        flatten_comps_into_deal(deal, comps_payload)

    if full_buyers_payload:
        full_list = (
            full_buyers_payload["buyers"]
            if isinstance(full_buyers_payload, dict)
            else full_buyers_payload
        )
        deal["buyers_full"] = full_list

        sub = (deal.get("subject_property") or {}).get("subdivision")
        anchor = (deal.get("arv_calculation") or {}).get("wholesale_anchor_ppsf")

        deal["buyers"] = score_and_rank_buyers_for_subject(
            full_list,
            subject_subdivision=sub,
            wholesale_anchor_ppsf=anchor,
            top_n=_TOP_N,
        )

    return deal
