#!/usr/bin/env python3
"""
generate_manual_review_doc.py — Manual Review Fallback for Florida Cash Real Estate.

Produces a one-page HTML + PDF "Manual Review Required" document when the
auto-underwriting pipeline cannot produce a valuation. Two trigger paths:

  1. Structural anomaly (Step 2.5): buildings_count >= 2
     → multi-building configs require eyes-on review.

  2. Zero-comp fallback (Step 3): the comp waterfall (neighborhood → zip →
     county) returned no comparable sales.
     → auto-valuation is impossible; a human needs to decide next steps.

The doc intentionally does NOT produce an MAO, ARV, or offer. It gives the
manual underwriter everything the pipeline DID collect (subject dossier,
CRM intel, what was tried in the comp waterfall) and tells them why
auto-valuation stopped and what to try next.
"""

from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional


# ─── HTML template ────────────────────────────────────────────────────────────
HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Manual Review Required — {address}</title>
<style>
  @page {{ size: letter; margin: 0.6in; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    color: #1a202c;
    line-height: 1.45;
    font-size: 11pt;
    margin: 0;
    padding: 0;
  }}
  .banner {{
    background: #fff5f5;
    border: 2px solid #c53030;
    border-radius: 6px;
    padding: 18px 22px;
    margin-bottom: 24px;
  }}
  .banner h1 {{
    margin: 0 0 6px 0;
    font-size: 18pt;
    color: #9b2c2c;
  }}
  .banner .subhead {{
    font-size: 11pt;
    color: #742a2a;
    margin: 0;
  }}
  h2 {{
    font-size: 13pt;
    color: #2c5282;
    border-bottom: 1px solid #cbd5e0;
    padding-bottom: 4px;
    margin-top: 22px;
    margin-bottom: 10px;
  }}
  .kv {{ display: grid; grid-template-columns: 180px 1fr; gap: 4px 14px; margin: 6px 0 10px 0; }}
  .kv .k {{ color: #4a5568; font-weight: 600; }}
  .kv .v {{ color: #1a202c; }}
  .reason-list {{ margin: 4px 0 0 20px; padding: 0; }}
  .reason-list li {{ margin-bottom: 4px; }}
  .trial-table {{
    width: 100%;
    border-collapse: collapse;
    margin: 6px 0 10px 0;
    font-size: 10pt;
  }}
  .trial-table th, .trial-table td {{
    border: 1px solid #cbd5e0;
    padding: 5px 8px;
    text-align: left;
  }}
  .trial-table th {{ background: #edf2f7; font-weight: 600; }}
  .next-steps {{
    background: #f0fff4;
    border-left: 4px solid #38a169;
    padding: 10px 14px;
    margin-top: 14px;
  }}
  .next-steps h3 {{ margin: 0 0 6px 0; font-size: 11pt; color: #276749; }}
  .next-steps ol {{ margin: 0 0 0 18px; padding: 0; }}
  .footer {{
    margin-top: 28px;
    padding-top: 10px;
    border-top: 1px solid #e2e8f0;
    font-size: 9pt;
    color: #718096;
  }}
</style>
</head>
<body>

<div class="banner">
  <h1>Manual Review Required</h1>
  <p class="subhead">Auto-underwriting halted: {trigger_headline}</p>
</div>

<h2>Subject Property</h2>
<div class="kv">
  <div class="k">Address</div><div class="v">{address}</div>
  <div class="k">County</div><div class="v">{county}</div>
  <div class="k">Zip</div><div class="v">{zip_code}</div>
  <div class="k">Legal Owner</div><div class="v">{legal_owner}</div>
  <div class="k">GLA (sqft)</div><div class="v">{gla}</div>
  <div class="k">Lot Size (sqft)</div><div class="v">{lot_sqft}</div>
  <div class="k">Beds / Baths</div><div class="v">{beds} / {baths}</div>
  <div class="k">Year Built</div><div class="v">{year_built}</div>
  <div class="k">Buildings Count</div><div class="v">{buildings_count}</div>
  <div class="k">Last Sale</div><div class="v">{last_sale}</div>
</div>

<h2>Why This Needs Manual Review</h2>
<ul class="reason-list">
{reasons_html}
</ul>

{waterfall_section}

{crm_section}

<div class="next-steps">
  <h3>Recommended Next Steps for the Manual Underwriter</h3>
  <ol>
{next_steps_html}
  </ol>
</div>

<div class="footer">
  Florida Cash Real Estate — Manual Review Fallback<br>
  Generated {generated_at} by the underwriting pipeline.
</div>

</body>
</html>
"""


WATERFALL_SECTION_TEMPLATE = """
<h2>Comp Waterfall Attempted</h2>
<p>The automated comp waterfall returned zero comparable sales. Rungs attempted:</p>
<table class="trial-table">
  <tr><th>Rung</th><th>Geography</th><th>Date Window</th><th>Comps Returned</th></tr>
{rungs_html}
</table>
"""


CRM_SECTION_TEMPLATE = """
<h2>CRM Intel Captured</h2>
<div class="kv">
  <div class="k">Motivation</div><div class="v">{motivation}</div>
  <div class="k">Occupancy</div><div class="v">{occupancy}</div>
  <div class="k">Property Status</div><div class="v">{property_status}</div>
  <div class="k">Assignee</div><div class="v">{assignee}</div>
  <div class="k">Last Contact</div><div class="v">{last_contact}</div>
  <div class="k">Asking Price</div><div class="v">{asking_price}</div>
  <div class="k">Condition Notes</div><div class="v">{condition_notes}</div>
</div>
"""


# ─── Helpers ──────────────────────────────────────────────────────────────────
def _g(d: dict, *path, default="—"):
    """Nested safe-get. `_g(deal, "subject_property", "gla")`."""
    cur = d
    for k in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
        if cur is None:
            return default
    if cur == "" or cur == [] or cur == {}:
        return default
    return cur


def _fmt_num(x, suffix=""):
    if x in (None, "—", "", 0):
        return "—"
    try:
        return f"{float(x):,.0f}{suffix}"
    except (TypeError, ValueError):
        return str(x)


# ─── Builders ────────────────────────────────────────────────────────────────
def build_manual_review_html(
    deal: dict,
    *,
    trigger: str,
    reasons: list[str],
    waterfall_rungs: Optional[list[dict]] = None,
    next_steps: Optional[list[str]] = None,
) -> str:
    """
    Assemble the Manual Review HTML string.

    Args:
      deal:            the pipeline's deal dict (same shape saved to deal.json)
      trigger:         "structural_anomaly" | "zero_comps" | "other"
      reasons:         plain-English bullets explaining why auto-UW stopped
      waterfall_rungs: list of {"rung": int, "geography": str, "window": str,
                                "returned": int} — only for zero_comps trigger
      next_steps:      recommended human actions; if None, defaults filled in
                       based on trigger.
    """
    sp = deal.get("subject_property", {}) or {}
    si = deal.get("seller_intel", {}) or {}

    trigger_headline = {
        "structural_anomaly": "subject property has a structural anomaly "
                              "(multi-building config) that breaks single-family "
                              "PPSF comping.",
        "zero_comps":         "the comp waterfall (neighborhood → zip → county) "
                              "returned zero comparable sales.",
    }.get(trigger, "auto-underwriting could not complete.")

    # Default next steps per trigger
    if next_steps is None:
        if trigger == "structural_anomaly":
            next_steps = [
                "Confirm the building configuration via photos or drive-by "
                "(main + ADU vs. duplex vs. house + detached garage apt).",
                "If duplex, pull true duplex comps instead of SFH comps.",
                "If main + ADU, split the GLA and value the main dwelling "
                "separately from the ADU.",
                "Run a cost approach (replacement cost new − depreciation + land) "
                "or income approach (cap rate × NOI) as a secondary anchor.",
                "Do not proceed to an offer without eyes-on inspection.",
            ]
        elif trigger == "zero_comps":
            next_steps = [
                "Widen the comp pull manually: try adjacent zips, loosen the "
                "sqft filter to ±30%, or extend the date window to 18 months.",
                "Check whether the subject is in a bad-area flag or an illiquid "
                "market (low transaction volume).",
                "Confirm property type matches available comps — if it is a "
                "condo/mobile/commercial misclassified as SFR, requeue.",
                "Pull an active-listing comp as a ceiling reference if no sold "
                "comps exist.",
                "Consider a cost approach or kick the deal back to dispositions "
                "for a pre-offer buyer quote.",
            ]
        else:
            next_steps = [
                "Pull additional data manually based on the reason above.",
                "Re-run the pipeline once the missing information is captured.",
            ]

    reasons_html = "\n".join(f"  <li>{r}</li>" for r in reasons) or "  <li>—</li>"
    next_steps_html = "\n".join(f"    <li>{s}</li>" for s in next_steps)

    waterfall_section = ""
    if trigger == "zero_comps" and waterfall_rungs:
        rungs_html = "\n".join(
            f"  <tr><td>{r.get('rung','—')}</td>"
            f"<td>{r.get('geography','—')}</td>"
            f"<td>{r.get('window','—')}</td>"
            f"<td>{r.get('returned', 0)}</td></tr>"
            for r in waterfall_rungs
        )
        waterfall_section = WATERFALL_SECTION_TEMPLATE.format(rungs_html=rungs_html)

    crm_section = ""
    if si:
        crm_section = CRM_SECTION_TEMPLATE.format(
            motivation      = _g(deal, "seller_intel", "motivation_level"),
            occupancy       = _g(deal, "seller_intel", "occupancy"),
            property_status = _g(deal, "seller_intel", "property_status"),
            assignee        = _g(deal, "seller_intel", "assignee"),
            last_contact    = _g(deal, "seller_intel", "last_contact"),
            asking_price    = _g(deal, "seller_intel", "asking_price"),
            condition_notes = _g(deal, "seller_intel", "condition_summary"),
        )

    last_sale_price = sp.get("last_sale_price")
    last_sale_date  = sp.get("last_sale_date")
    last_sale = "—"
    if last_sale_price or last_sale_date:
        last_sale = f"${_fmt_num(last_sale_price)} ({last_sale_date or 'date unknown'})"

    return HTML_TEMPLATE.format(
        address         = _g(deal, "subject_property", "address"),
        county          = _g(deal, "subject_property", "county"),
        zip_code        = _g(deal, "subject_property", "zip"),
        legal_owner     = _g(deal, "subject_property", "legal_owner"),
        gla             = _fmt_num(sp.get("gla"), " sqft"),
        lot_sqft        = _fmt_num(sp.get("lot_size_sqft"), " sqft"),
        beds            = sp.get("beds") or "—",
        baths           = sp.get("baths") or "—",
        year_built      = sp.get("year_built") or "—",
        buildings_count = sp.get("buildings_count") or "—",
        last_sale       = last_sale,
        trigger_headline= trigger_headline,
        reasons_html    = reasons_html,
        waterfall_section = waterfall_section,
        crm_section     = crm_section,
        next_steps_html = next_steps_html,
        generated_at    = datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


def write_manual_review(
    deal: dict,
    out_dir: Path,
    *,
    trigger: str,
    reasons: list[str],
    waterfall_rungs: Optional[list[dict]] = None,
    next_steps: Optional[list[str]] = None,
) -> dict:
    """
    Write the Manual Review doc as HTML (always) and PDF (best-effort).
    Returns {"html": Path, "pdf": Path | None}.
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    html = build_manual_review_html(
        deal,
        trigger=trigger,
        reasons=reasons,
        waterfall_rungs=waterfall_rungs,
        next_steps=next_steps,
    )

    html_path = out_dir / "MANUAL_REVIEW.html"
    html_path.write_text(html, encoding="utf-8")

    pdf_path: Optional[Path] = None
    # Best-effort PDF render — silent if weasyprint / wkhtmltopdf aren't available
    try:
        from weasyprint import HTML as _WP  # type: ignore
        pdf_path = out_dir / "MANUAL_REVIEW.pdf"
        _WP(string=html).write_pdf(str(pdf_path))
    except Exception:
        pdf_path = None

    return {"html": html_path, "pdf": pdf_path}


# ─── CLI ──────────────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(
        description="Generate a Manual Review fallback document from a deal.json."
    )
    p.add_argument("deal_json", help="Path to deal.json")
    p.add_argument("--out-dir", required=True, help="Output directory")
    p.add_argument("--trigger", required=True,
                   choices=["structural_anomaly", "zero_comps", "other"])
    p.add_argument("--reason", action="append", default=[],
                   help="Reason bullet (may be passed multiple times)")
    args = p.parse_args()

    with open(args.deal_json) as f:
        deal = json.load(f)

    result = write_manual_review(
        deal,
        Path(args.out_dir),
        trigger=args.trigger,
        reasons=args.reason,
    )
    print(f"HTML: {result['html']}")
    if result["pdf"]:
        print(f"PDF:  {result['pdf']}")
    else:
        print("PDF:  (skipped — weasyprint not installed)")


if __name__ == "__main__":
    main()
