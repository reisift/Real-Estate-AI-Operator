#!/usr/bin/env python3
"""
render_html_report.py — Florida Cash Real Estate HTML Report Renderer
======================================================================
Takes a deal.json file (produced by pipeline.py) and generates a self-contained
HTML underwriting report. No external dependencies except Python stdlib.

Usage:
    python render_html_report.py deal.json output.html
    python render_html_report.py Reports/123-main-st/deal.json Reports/123-main-st/report.html
"""

import json
import sys
from pathlib import Path
from datetime import datetime


# ─── Helpers ──────────────────────────────────────────────────────────────────

def fmt_dollar(val, default="—"):
    if val is None: return default
    try: return f"${float(val):,.0f}"
    except: return default

def fmt_pct(val, default="—"):
    if val is None: return default
    try: return f"{float(val):.1f}%"
    except: return default

def fmt_ppsf(val, default="—"):
    if val is None: return default
    try: return f"${float(val):.2f}/SF"
    except: return default

def fmt_num(val, default="—"):
    if val is None: return default
    try: return f"{float(val):,.0f}"
    except: return default

def safe_float(val, default=0.0):
    try: return float(val)
    except: return default

def gap_color(signal):
    return {"green": "#27ae60", "yellow": "#f39c12", "red": "#e74c3c"}.get(signal, "#7f8c8d")

def condition_badge(condition):
    colors = {
        "insurable":        ("#27ae60", "✓ Insurable"),
        "needs_replacement": ("#e74c3c", "✗ Needs Replacement"),
        "unknown":          ("#f39c12", "? Unknown"),
    }
    color, label = colors.get(condition, ("#7f8c8d", condition or "Unknown"))
    return f'<span class="badge" style="background:{color}">{label}</span>'

def sub_type_badge(sub_type):
    labels = {
        "rental_cash":           ("Rental Cash",    "#2980b9"),
        "rental_financed":       ("Rental Financed","#8e44ad"),
        "brrr":                  ("BRRR Purchase",  "#16a085"),
        "post_flip_llc":         ("Post-Flip LLC",  "#e67e22"),
        "high_owner_occupant":   ("Owner-Occupant", "#27ae60"),
        "low_mls_sale":          ("Low MLS Sale",   "#c0392b"),
        "developer_acquisition": ("Developer/Land", "#c0392b"),
    }
    label, color = labels.get(sub_type, (sub_type or "—", "#95a5a6"))
    return f'<span class="badge badge-sm" style="background:{color}">{label}</span>'

def financing_badge(financing_type):
    if financing_type == "cash":
        return '<span class="badge badge-sm" style="background:#27ae60">Cash</span>'
    elif financing_type == "financed":
        return '<span class="badge badge-sm" style="background:#8e44ad">Financed</span>'
    return '<span style="color:#95a5a6;font-size:11px">—</span>'

def source_filter_badge(source):
    """Tags which comping sweep / SiftMap filter each comp came from."""
    labels = {
        "closest_sold":             ("Closest Sold",  "#2c3e50", "Sweep 1: closest recent sales (Redfin/Zillow)"),
        "size_matched":             ("Size-Match",    "#16a085", "Sweep 2: size-matched within 1.5 mi"),
        "flip_pending":             ("Flip / Pending","#e67e22", "Sweep 3: SiftMap flips + pending investor transactions"),
        "cash_entity":              ("Cash Entity",   "#2980b9", "SiftMap: cash business-entity purchase still held"),
        "pending_invest":           ("Portfolio Owner","#8e44ad","SiftMap: pending transaction by 3+ property owner"),
        "pre_wholetail_acquisition":("Pre-Wholetail", "#16a085", "SiftMap: wholesale/flip acquisition at distressed price"),
        "land_play":                ("Land Play",     "#c0392b", "SiftMap: teardown / developer acquisition — verify before using"),
    }
    label, color, tip = labels.get(source, (source or "—", "#95a5a6", ""))
    return f'<span class="badge badge-sm" style="background:{color}" title="{tip}">{label}</span>'


# ─── CSS ──────────────────────────────────────────────────────────────────────

CSS = """
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

@page { size: letter landscape; margin: 0.35in; }
.section-comps table, .section-buyers table { font-size: 11px; table-layout: fixed; }
.section-comps th, .section-comps td,
.section-buyers th, .section-buyers td { padding: 5px 6px !important; word-wrap: break-word; }

body {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    font-size: 14px;
    color: #2c3e50;
    background: #f0f2f5;
    line-height: 1.5;
}

.report-wrap {
    max-width: 1040px;
    margin: 0 auto;
    padding: 0 0 60px;
}

/* ── Cover Header ── */
.cover {
    background: linear-gradient(135deg, #1a2332 0%, #2c3e50 100%);
    color: white;
    padding: 32px 40px 28px;
    position: relative;
}
.cover-address { font-size: 22px; font-weight: 700; margin-bottom: 4px; }
.cover-sub { font-size: 13px; color: #a0aec0; }
.cover-badge {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
    margin-top: 12px;
}
.cover-badge-green { background: #27ae60; }
.cover-badge-yellow { background: #f39c12; color: #1a2332; }
.cover-badge-red { background: #e74c3c; }
.cover-badge-gray { background: #7f8c8d; }

/* ── KPI Strip ── */
.kpi-strip {
    background: #1a2332;
    border-top: 1px solid #2d3d52;
    padding: 16px 40px;
    display: flex;
    gap: 0;
    flex-wrap: wrap;
}
.kpi-item {
    flex: 1;
    min-width: 130px;
    padding: 0 20px;
    border-right: 1px solid #2d3d52;
}
.kpi-item:first-child { padding-left: 0; }
.kpi-item:last-child { border-right: none; }
.kpi-label { font-size: 10px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 0.8px; margin-bottom: 4px; }
.kpi-value { font-size: 18px; font-weight: 700; color: white; }
.kpi-value-accent { color: #e67e22; }
.kpi-value-green { color: #27ae60; }
.kpi-value-red { color: #e74c3c; }
.kpi-value-yellow { color: #f39c12; }

/* ── Sections ── */
.section {
    background: white;
    margin: 16px 0;
    border-radius: 8px;
    overflow: hidden;
    box-shadow: 0 1px 4px rgba(0,0,0,0.08);
}
.section-header {
    padding: 12px 24px;
    font-size: 13px;
    font-weight: 700;
    color: white;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    background: #e67e22;
    display: flex;
    align-items: center;
    gap: 8px;
}
.section-header.dark { background: #1a2332; }
.section-header.green { background: #27ae60; }
.section-header.red { background: #e74c3c; }
.section-header.gray { background: #7f8c8d; }
.section-header.accent { background: #e67e22; }
.section-body { padding: 20px 24px; }

/* ── Two-column layout ── */
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.three-col { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; }

/* ── Detail Grid ── */
.detail-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 12px; }
.detail-item { }
.detail-label { font-size: 10px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 2px; }
.detail-value { font-size: 15px; font-weight: 600; color: #2c3e50; }

/* ── Tables ── */
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th {
    background: #1a2332;
    color: white;
    padding: 8px 10px;
    text-align: left;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.4px;
    white-space: nowrap;
}
td { padding: 8px 10px; border-bottom: 1px solid #f0f0f0; vertical-align: middle; }
tr:nth-child(even) td { background: #f8f9fa; }
tr:hover td { background: #eef2ff; }
.td-right { text-align: right; }
.td-center { text-align: center; }
.td-mono { font-family: 'JetBrains Mono', monospace; font-size: 12px; }
.flip-row td { background: #fff3e0 !important; }
.flip-row:hover td { background: #ffe0b2 !important; }

/* ── Badges ── */
.badge {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 12px;
    font-size: 11px;
    font-weight: 600;
    color: white;
    white-space: nowrap;
}
.badge-sm { padding: 2px 7px; font-size: 10px; }
.badge-as-is { background: #7f8c8d; }
.badge-arv { background: #e67e22; }
.badge-wholesale { background: #8e44ad; }
/* Legacy aliases — safe to remove once all JSON is migrated */
.badge-bucket-a { background: #7f8c8d; }
.badge-bucket-b { background: #e67e22; }

/* ── Info Boxes / Call-out Cards ── */
.info-card {
    background: #f8f9fa;
    border-left: 4px solid #e67e22;
    border-radius: 4px;
    padding: 14px 16px;
    margin-bottom: 12px;
}
.info-card.green { border-color: #27ae60; background: #f0faf5; }
.info-card.red { border-color: #e74c3c; background: #fdf2f2; }
.info-card.yellow { border-color: #f39c12; background: #fdfaf0; }
.info-card.dark { border-color: #1a2332; background: #f0f2f5; }
.info-card-title { font-weight: 700; font-size: 13px; margin-bottom: 6px; }
.info-card-body { font-size: 13px; color: #4a5568; }

/* ── CapEx Grid ── */
.capex-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; }
.capex-card {
    background: #f8f9fa;
    border: 1px solid #e9ecef;
    border-radius: 6px;
    padding: 14px 16px;
}
.capex-card.needs_replacement { border-color: #e74c3c; background: #fdf2f2; }
.capex-card.insurable { border-color: #27ae60; background: #f0faf5; }
.capex-card.unknown { border-color: #f39c12; background: #fdfaf0; }
.capex-system { font-size: 11px; font-weight: 700; text-transform: uppercase; color: #7f8c8d; margin-bottom: 6px; }
.capex-notes { font-size: 11px; color: #7f8c8d; margin-top: 4px; }

/* ── Offer Spectrum ── */
.spectrum-wrap { margin: 20px 0 8px; }
.spectrum-label { font-size: 11px; color: #7f8c8d; margin-bottom: 6px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; }
.spectrum-bar-wrap { position: relative; height: 32px; border-radius: 4px; overflow: visible; }
.spectrum-bar { height: 100%; border-radius: 4px; display: flex; }
.spec-red   { background: #e74c3c; flex: 0 0 30%; border-radius: 4px 0 0 4px; }
.spec-yellow { background: #f39c12; flex: 0 0 20%; }
.spec-green  { background: #27ae60; flex: 0 0 20%; }
.spec-gray   { background: #bdc3c7; flex: 1; border-radius: 0 4px 4px 0; }
.spectrum-markers { display: flex; justify-content: space-between; margin-top: 4px; flex-wrap: wrap; gap: 4px; }
.spec-marker { font-size: 10px; color: #7f8c8d; text-align: center; }
.spec-marker strong { display: block; font-size: 11px; color: #2c3e50; }

/* ── Seller Gap Signal ── */
.gap-signal-box {
    display: flex;
    align-items: center;
    gap: 20px;
    padding: 16px 20px;
    border-radius: 6px;
    margin-bottom: 16px;
}
.gap-signal-pct {
    font-size: 42px;
    font-weight: 800;
    line-height: 1;
}
.gap-signal-detail { flex: 1; }
.gap-signal-label { font-size: 12px; text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 4px; font-weight: 600; }
.gap-signal-action { font-size: 13px; }

/* ── Value Tier Cards ── */
.tier-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 16px; }
.tier-card {
    border: 1px solid #e9ecef;
    border-radius: 8px;
    overflow: hidden;
}
.tier-header { padding: 10px 14px; font-size: 12px; font-weight: 700; color: white; text-transform: uppercase; }
.tier-body { padding: 14px; }
.tier-value { font-size: 22px; font-weight: 800; margin-bottom: 4px; }
.tier-mao { font-size: 12px; color: #7f8c8d; }
.tier-mao strong { color: #e67e22; }

/* ── Rehab Scenario ── */
.scenario-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }
.scenario-card {
    border: 1px solid #e9ecef;
    border-radius: 8px;
    padding: 16px;
    background: #f8f9fa;
}
.scenario-name { font-size: 12px; font-weight: 700; text-transform: uppercase; color: #7f8c8d; margin-bottom: 4px; }
.scenario-ppsf { font-size: 11px; color: #95a5a6; margin-bottom: 10px; }
.scenario-cost { font-size: 20px; font-weight: 800; color: #1a2332; margin-bottom: 4px; }
.scenario-row { display: flex; justify-content: space-between; font-size: 12px; padding: 3px 0; border-bottom: 1px solid #e9ecef; }
.scenario-row:last-child { border: none; }
.scenario-row .lbl { color: #7f8c8d; }
.scenario-row .val { font-weight: 600; }
.flag-red { color: #e74c3c; }
.flag-green { color: #27ae60; }
.flag-yellow { color: #f39c12; }

/* ── Holding Cost Table ── */
.hc-table { width: 100%; }
.hc-row { display: flex; justify-content: space-between; padding: 7px 0; border-bottom: 1px solid #f0f0f0; font-size: 13px; }
.hc-row:last-child { border: none; font-weight: 700; font-size: 14px; }
.hc-label { color: #4a5568; }
.hc-value { font-weight: 600; color: #1a2332; }

/* ── Caveat list ── */
.caveat-list { list-style: none; }
.caveat-list li {
    padding: 10px 14px;
    margin-bottom: 8px;
    background: #fff8f0;
    border-left: 3px solid #e67e22;
    border-radius: 0 4px 4px 0;
    font-size: 13px;
    color: #4a5568;
}

/* ── Buyer table ── */
.buyer-type-flipper { color: #e67e22; font-weight: 700; }
.buyer-type-landlord { color: #2980b9; font-weight: 700; }
.buyer-type-developer { color: #27ae60; font-weight: 700; }

/* ── ARV Box ── */
.arv-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #f0f0f0; font-size: 13px; }
.arv-row:last-child { border: none; font-weight: 700; font-size: 15px; background: #1a2332; color: white; padding: 10px 12px; border-radius: 4px; margin-top: 6px; }
.arv-label { color: #4a5568; }
.arv-label.arv-final { color: white; }
.arv-value { font-weight: 600; }
.arv-note { font-size: 11px; color: #95a5a6; }

/* ── Divider ── */
.divider { border: none; border-top: 1px solid #e9ecef; margin: 16px 0; }

/* ── Debt table ── */
.debt-total-row td { font-weight: 700; background: #fff3e0 !important; }

/* ── Footer ── */
.footer {
    text-align: center;
    padding: 24px;
    font-size: 11px;
    color: #95a5a6;
}

/* ── Responsive ── */
@media (max-width: 768px) {
    .kpi-strip { flex-direction: column; }
    .kpi-item { border-right: none; border-bottom: 1px solid #2d3d52; padding: 8px 0; }
    .tier-grid, .scenario-grid, .two-col, .three-col { grid-template-columns: 1fr; }
    .cover, .kpi-strip, .section-body { padding-left: 16px; padding-right: 16px; }
}

/* ── Print / PDF layout ── */
/* Note: primary @page rule is at the top of this CSS (letter landscape).
   Leaving this block removed intentionally so nothing cascades over it. */
@media print {
    body { background: white; }
    .report-wrap { padding: 0; }
    .section { box-shadow: none; margin: 8px 0; }
}
.section,
.snapshot-card,
.info-card,
.capex-card,
.scenario-card,
.tier-card,
.gap-signal-box {
    page-break-inside: avoid;
    break-inside: avoid;
}
table { page-break-inside: auto; }
thead { display: table-header-group; }
tfoot { display: table-footer-group; }
tr { page-break-inside: avoid; break-inside: avoid; }
.section-header {
    page-break-after: avoid;
    break-after: avoid;
}
.cover,
.kpi-strip,
.deal-snapshot {
    page-break-inside: avoid;
    break-inside: avoid;
}
h1, h2, h3, .deal-snapshot-title, .info-card-title {
    page-break-after: avoid;
    break-after: avoid;
}
"""


# ─── Section Builders ─────────────────────────────────────────────────────────

def build_head(data: dict) -> str:
    addr = data.get("subject_property", {}).get("address", "Property")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Underwriting Report — {addr}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head>
<body>
<div class="report-wrap">"""


def build_cover(data: dict) -> str:
    prop  = data.get("subject_property", {})
    offer = data.get("offer_analysis", {})
    exit_ = offer.get("recommended_exit", "")
    signal = offer.get("seller_gap_signal", "")
    badge_cls = {"green": "cover-badge-green", "yellow": "cover-badge-yellow",
                 "red": "cover-badge-red"}.get(signal, "cover-badge-gray")
    exit_label = exit_.replace("_", " ").title() if exit_ else "Pending Analysis"
    generated = datetime.now().strftime("%B %d, %Y")

    return f"""
<div class="cover">
  <div class="cover-address">{prop.get("address", "Property Address")}</div>
  <div class="cover-sub">{prop.get("city", "")}, {prop.get("state", "FL")} {prop.get("zip", "")} &nbsp;·&nbsp; Generated {generated} &nbsp;·&nbsp; Florida Cash Real Estate</div>
  <div>
    <span class="cover-badge {badge_cls}">Recommended Exit: {exit_label}</span>
  </div>
</div>"""


def build_kpi_strip(data: dict) -> str:
    offer = data.get("offer_analysis", {})
    arv   = data.get("arv_calculation", {})
    wes   = data.get("wholesale_exit_summary", {})
    ladder = data.get("offer_ladder", {})
    signal = offer.get("seller_gap_signal", "")
    gap_cls = {"green": "kpi-value-green", "yellow": "kpi-value-yellow", "red": "kpi-value-red"}.get(signal, "")

    kpis = [
        ("ARV",           fmt_dollar(arv.get("final_arv")),                           "kpi-value-accent"),
        ("Market Ceiling",fmt_dollar(wes.get("market_ceiling")),                      ""),
        ("Wholesale Exit",fmt_dollar(offer.get("wholesale_exit")),                    ""),
        ("Walk-Away",     fmt_dollar(offer.get("walk_away_price") or offer.get("adjusted_mao")), ""),
        ("Target Offer",  fmt_dollar(offer.get("target_offer")),                      ""),
        ("Opening",       fmt_dollar(offer.get("opening_offer")),                     "kpi-value-green"),
        ("Seller Ask",    fmt_dollar(offer.get("seller_ask")),                        ""),
        ("Gap %",         fmt_pct(offer.get("seller_gap_pct")),                       gap_cls),
    ]

    items = "".join(
        f'<div class="kpi-item"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value {cls}">{val}</div></div>'
        for label, val, cls in kpis
    )
    return f'<div class="kpi-strip">{items}</div>'


def build_deal_snapshot(data: dict) -> str:
    """
    Top-of-report executive summary. Shows: IF WE BUY AT $X, this is what we make.
    Each card: purchase + rehab → investor sell range → wholesale fee range + flip net.
    """
    snap = data.get("deal_snapshot", {})
    if not snap:
        return ""

    ws_low   = snap.get("wholesale_low")
    ws_high  = snap.get("wholesale_high")
    ws_max   = snap.get("wholesale_max")
    rehab    = snap.get("rehab_assumed")
    arv      = snap.get("arv")
    flip_walk= snap.get("flip_walk_away")
    exit_mode = (snap.get("exit_mode") or data.get("offer_ladder", {}).get("exit_mode") or "wholesale").lower()
    flip_mode = exit_mode == "flip"

    def card(c, color, note=""):
        if not c: return ""
        p = c.get("purchase_price")
        r = c.get("rehab_cost")
        wl = c.get("wholesale_low")
        wh = c.get("wholesale_high")
        fee_lo = c.get("wholesale_fee_low")
        fee_hi = c.get("wholesale_fee_high")
        flip_n = c.get("flip_net")
        flip_r = c.get("flip_roi")

        # Flag a thin wholesale (< $15K) as a WARNING
        thin_ws = fee_lo is not None and fee_lo < 15000
        ws_low_style = "color:#e74c3c" if thin_ws else "color:#27ae60"

        # Flag a weak flip (< $30K) as a WARNING
        weak_flip = flip_n is not None and flip_n < 30000
        flip_style = "color:#e74c3c" if weak_flip else "color:#27ae60"

        # Flip-mode: hide the wholesale-fee path, show only flip net wider.
        if flip_mode:
            flow_line = (
                f'Buy at <strong>{fmt_dollar(p)}</strong>'
                f'&nbsp;·&nbsp; Rehab <strong>{fmt_dollar(r)}</strong>'
                f'&nbsp;·&nbsp; Sell retail at ARV <strong>{fmt_dollar(arv)}</strong>'
            )
            paths = f"""
    <div class="snapshot-paths" style="grid-template-columns:1fr">
      <div class="snapshot-path">
        <div class="snapshot-path-label">Flip Net Profit</div>
        <div class="snapshot-path-value">
          <span style="{flip_style}"><strong>{fmt_dollar(flip_n)}</strong></span>
          <span style="color:#95a5a6;font-size:11px"> &nbsp;{fmt_pct(flip_r)} ROI</span>
        </div>
        <div class="snapshot-path-note">after rehab, holding, buying, selling — flip exit</div>
      </div>
    </div>"""
        else:
            flow_line = (
                f'Buy at <strong>{fmt_dollar(p)}</strong>'
                f'&nbsp;·&nbsp; Rehab <strong>{fmt_dollar(r)}</strong>'
                f'&nbsp;·&nbsp; Sell to flipper at <strong>{fmt_dollar(wl)}–{fmt_dollar(wh)}</strong>'
            )
            paths = f"""
    <div class="snapshot-paths">
      <div class="snapshot-path">
        <div class="snapshot-path-label">Wholesale Fee Range</div>
        <div class="snapshot-path-value">
          <span style="{ws_low_style}"><strong>{fmt_dollar(fee_lo)}</strong></span>
          <span style="color:#95a5a6"> → </span>
          <span style="color:#27ae60"><strong>{fmt_dollar(fee_hi)}</strong></span>
        </div>
        <div class="snapshot-path-note">low = $30K flipper margin · high = 75th pct market</div>
      </div>
      <div class="snapshot-path">
        <div class="snapshot-path-label">Flip Net (if we keep it)</div>
        <div class="snapshot-path-value">
          <span style="{flip_style}"><strong>{fmt_dollar(flip_n)}</strong></span>
          <span style="color:#95a5a6;font-size:11px"> &nbsp;{fmt_pct(flip_r)} ROI</span>
        </div>
        <div class="snapshot-path-note">after rehab, holding, buying, selling</div>
      </div>
    </div>"""

        return f"""
<div class="snapshot-card" style="border-left:5px solid {color}">
  <div class="snapshot-header">
    <div class="snapshot-label" style="color:{color}">{c.get('label','—')}</div>
    <div class="snapshot-price">{fmt_dollar(p)}</div>
  </div>
  <div class="snapshot-body">
    <div class="snapshot-flow">{flow_line}</div>
    {paths}
    {note}
  </div>
</div>"""

    cards_html = (
        card(snap.get("opening"),   "#27ae60") +
        card(snap.get("target"),    "#f39c12") +
        card(snap.get("walkaway"),  "#e67e22",
             note='<div class="snapshot-warning">⚠ Wholesale fee disappears above this price — but flip path still alive.</div>') +
        card(snap.get("flip_walk"), "#c0392b",
             note='<div class="snapshot-warning">🚫 Highest price where flip still nets $30K. No deal above this.</div>')
    )

    snapshot_css = """
<style>
.deal-snapshot { padding: 20px 40px; background: linear-gradient(to bottom, #ffffff 0%, #f8f9fa 100%); }
.deal-snapshot-title { font-size: 18px; font-weight: 800; color: #1a2332; margin-bottom: 4px; }
.deal-snapshot-subtitle { font-size: 12px; color: #7f8c8d; margin-bottom: 18px; }
.snapshot-card { background: white; border-radius: 6px; padding: 14px 18px; margin-bottom: 10px; box-shadow: 0 1px 4px rgba(0,0,0,0.06); }
.snapshot-header { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px; }
.snapshot-label { font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; }
.snapshot-price { font-size: 22px; font-weight: 800; color: #1a2332; font-family: 'Roboto Mono', monospace; }
.snapshot-flow { font-size: 13px; color: #4a5568; margin-bottom: 10px; }
.snapshot-paths { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; padding-top: 8px; border-top: 1px solid #ecf0f1; }
.snapshot-path-label { font-size: 10px; text-transform: uppercase; color: #95a5a6; letter-spacing: 0.5px; margin-bottom: 2px; }
.snapshot-path-value { font-size: 18px; font-family: 'Roboto Mono', monospace; }
.snapshot-path-note { font-size: 10px; color: #bdc3c7; margin-top: 2px; }
.snapshot-warning { margin-top: 10px; padding: 8px 10px; background: #fdf6ec; border-left: 3px solid #f39c12; border-radius: 3px; font-size: 11px; color: #7f8c8d; }
</style>
"""

    if flip_mode:
        subtitle = (
            f"Exit = <strong>retail flip</strong> (wholesale market too thin to clear assignment fee). "
            f"Rehab assumed: {fmt_dollar(rehab)} (worst case). ARV: {fmt_dollar(arv)}. "
            f"Flip walk-away floor (min $30K net): <strong>{fmt_dollar(flip_walk)}</strong>."
        )
    else:
        subtitle = (
            f"Rehab assumed: {fmt_dollar(rehab)} (worst case). "
            f"Flipper sell range: {fmt_dollar(ws_low)} (disciplined, $30K flipper margin) to {fmt_dollar(ws_high)} (75th pct of actual flipper buys, top anchor {fmt_dollar(ws_max)}). "
            f"ARV: {fmt_dollar(arv)}."
        )

    return f"""
{snapshot_css}
<div class="deal-snapshot">
  <div class="deal-snapshot-title">🎯 Deal Snapshot — What You Make at Each Buy Price</div>
  <div class="deal-snapshot-subtitle">{subtitle}</div>
  {cards_html}
</div>"""


def build_property_details(data: dict) -> str:
    prop = data.get("subject_property", {})
    market = data.get("market_overview", {})
    arv = data.get("arv_calculation", {})

    fields = [
        ("Property Type", prop.get("property_type") or "Single Family"),
        ("Year Built",    prop.get("year_built") or "—"),
        ("Beds / Baths",  f"{prop.get('beds','?')} / {prop.get('baths','?')}"),
        ("GLA (Assessor)",f"{fmt_num(prop.get('gla'))} SF"),
        ("Lot Size",      f"{fmt_num(prop.get('lot_size_sqft'))} SF" if prop.get("lot_size_sqft") else "—"),
        ("Legal Owner",   prop.get("legal_owner") or "—"),
        ("Last Sale",     f"{fmt_dollar(prop.get('last_sale_price'))} ({prop.get('last_sale_date','')[:7] or '—'})"),
        ("Homestead",     "Yes" if prop.get("homestead") else "No" if prop.get("homestead") is False else "—"),
        ("Market DOM",    f"{market.get('median_dom','—')} days (median)" if market.get("median_dom") else "—"),
        ("Active @ ARV",  str(market.get("active_listings_at_arv","—")) + " listings"),
        ("Market Trend",  market.get("market_trend","—").title()),
        ("ARV Confidence",arv.get("confidence_level","—").title()),
    ]

    items = "".join(
        f'<div class="detail-item"><div class="detail-label">{lbl}</div>'
        f'<div class="detail-value">{val}</div></div>'
        for lbl, val in fields
    )
    return f"""
<div class="section">
  <div class="section-header dark">1. Property Details &amp; Market Overview</div>
  <div class="section-body">
    <div class="detail-grid">{items}</div>
  </div>
</div>"""


def build_capex_section(data: dict) -> str:
    capex = data.get("capex_assessment", {})
    systems = ["roof", "hvac", "water_heater", "plumbing", "electrical"]
    system_labels = {"roof": "Roof", "hvac": "HVAC", "water_heater": "Water Heater",
                     "plumbing": "Plumbing", "electrical": "Electrical"}

    unknown_count = sum(1 for s in systems if capex.get(s, {}).get("condition") == "unknown")
    needs_repl    = sum(1 for s in systems if capex.get(s, {}).get("condition") == "needs_replacement")

    cards = ""
    for s in systems:
        item = capex.get(s, {})
        cond = item.get("condition", "unknown")
        age  = item.get("age_years")
        notes = item.get("notes", "")
        age_str = f" · {age}yrs old" if age else ""
        cards += f"""
<div class="capex-card {cond}">
  <div class="capex-system">{system_labels[s]}</div>
  {condition_badge(cond)}
  <div class="capex-notes">{age_str}{(' · ' + notes) if notes else ''}</div>
</div>"""

    # Junk removal
    junk = capex.get("junk_removal", {})
    junk_cost = junk.get("estimated_cost")
    junk_notes = junk.get("notes", "")
    junk_str = fmt_dollar(junk_cost) if junk_cost else "Not assessed"

    flag = ""
    if unknown_count > 0 or needs_repl > 0:
        flag = f'<div class="info-card yellow" style="margin-top:14px"><div class="info-card-title">⚠ CapEx Risk Flag</div><div class="info-card-body">{unknown_count} unknown system(s), {needs_repl} needing replacement. Use Full Gut scenario ($50/sqft) until confirmed via inspection.</div></div>'

    return f"""
<div class="section">
  <div class="section-header" style="background:#c0392b">2. Capital Expenditure Assessment</div>
  <div class="section-body">
    <div class="capex-grid">{cards}
      <div class="capex-card">
        <div class="capex-system">Junk Removal</div>
        <div style="font-weight:600;margin:4px 0">{junk_str}</div>
        <div class="capex-notes">{junk_notes}</div>
      </div>
    </div>
    <div style="margin-top:12px;font-size:13px;color:#7f8c8d">
      <strong>Estimated Total CapEx:</strong> {fmt_dollar(capex.get("estimated_capex_cost"))}
    </div>
    {flag}
  </div>
</div>"""


def build_property_debts(data: dict) -> str:
    debts = data.get("property_debts", {})
    total = debts.get("total_encumbrances")
    confirmed = debts.get("confirmed", False)
    notes = debts.get("notes", "")

    fields = [
        ("Back Taxes",              debts.get("back_taxes")),
        ("Mortgage Arrears",        debts.get("mortgage_arrears")),
        ("Code Enforcement Liens",  debts.get("code_enforcement_liens")),
        ("Unpermitted Work / Permits", debts.get("unpermitted_work_cost")),
        ("Probate / Estate Costs",  debts.get("probate_estate_costs")),
        ("HOA Arrears",             debts.get("hoa_arrears")),
        ("Other",                   debts.get("other")),
    ]

    has_any = any(v for _, v in fields)
    if not has_any and not notes:
        return f"""
<div class="section">
  <div class="section-header" style="background:#7f8c8d">3. Property Debts &amp; Encumbrances</div>
  <div class="section-body">
    <div class="info-card green"><div class="info-card-body">✓ No encumbrances identified. Confirm at title before going hard.</div></div>
  </div>
</div>"""

    rows = "".join(
        f'<tr><td>{lbl}</td><td class="td-right td-mono">{fmt_dollar(val)}</td>'
        f'<td style="font-size:11px;color:#95a5a6">{"Confirmed" if confirmed else "Unconfirmed"}</td></tr>'
        for lbl, val in fields if val
    )

    conf_warn = "" if confirmed else '<div class="info-card yellow" style="margin-top:14px"><div class="info-card-title">⚠ Unconfirmed Amounts</div><div class="info-card-body">These figures are estimates. Do not proceed to contract without verifying exact amounts via county records and title search.</div></div>'

    return f"""
<div class="section">
  <div class="section-header" style="background:#c0392b">3. Property Debts &amp; Encumbrances</div>
  <div class="section-body">
    <table>
      <thead><tr><th>Encumbrance</th><th class="td-right">Amount</th><th>Status</th></tr></thead>
      <tbody>
        {rows}
        <tr class="debt-total-row">
          <td><strong>Total Deducted from MAO</strong></td>
          <td class="td-right td-mono"><strong>{fmt_dollar(total) if total else "—"}</strong></td>
          <td></td>
        </tr>
      </tbody>
    </table>
    {f'<div style="margin-top:8px;font-size:12px;color:#4a5568">{notes}</div>' if notes else ''}
    {conf_warn}
  </div>
</div>"""


def build_arv_section(data: dict) -> str:
    arv = data.get("arv_calculation", {})
    ca  = data.get("comp_analysis", data.get("bucket_analysis", {}))
    as_is     = ca.get("as_is",     ca.get("bucket_a",      ca.get("unrenovated", {})))
    arv_comps = ca.get("arv",       ca.get("bucket_b",      ca.get("renovated",   {})))
    anchor    = ca.get("wholesale", ca.get("wholesale_anchor", {}))

    premium = arv.get("market_premium_pct")
    premium_str = f"+{premium:.1f}% renovation premium" if premium else "—"

    # Accept new (as_is_ppsf/arv_ppsf) or legacy (base_ppsf/renovated_ppsf) keys
    as_is_ppsf_val = arv.get("as_is_ppsf", arv.get("base_ppsf"))
    arv_ppsf_val   = arv.get("arv_ppsf",   arv.get("renovated_ppsf"))

    rows = [
        ("As-Is PPSF (Rental Condition)",  fmt_ppsf(as_is_ppsf_val),
         f"{as_is.get('count','?')} comps · cash:{as_is.get('cash_count','?')} / financed:{as_is.get('financed_count','?')}"),
        ("ARV PPSF (Renovated)",           fmt_ppsf(arv_ppsf_val),
         premium_str),
        ("Wholesale Anchor PPSF",          fmt_ppsf(arv.get("wholesale_anchor_ppsf")),
         anchor.get("source", "—").replace("_"," ").title() + (f" ({anchor.get('comp_count','?')} data pts)" if anchor.get("comp_count") else "")),
        ("Subject GLA",                    f"{fmt_num(arv.get('subject_gla'))} SF", "Assessor-confirmed"),
        ("Feature Adjustments",            fmt_dollar(arv.get("feature_adjustments")), "Bed/bath/lot/garage deltas"),
    ]

    final_arv = arv.get("final_arv")
    confidence = arv.get("confidence_level","").upper()
    band = arv.get("confidence_band_pct")
    conf_str = f"{confidence} confidence" + (f" (±{band:.0f}%)" if band else "")

    arv_rows = "".join(
        f'<div class="arv-row"><span class="arv-label">{lbl}</span>'
        f'<span style="text-align:right"><span class="arv-value">{val}</span>'
        f'<span class="arv-note" style="display:block">{note}</span></span></div>'
        for lbl, val, note in rows
    )

    ceiling_flag = ""
    if arv.get("active_listings_ceiling_flag"):
        ceiling_flag = f'<div class="info-card yellow" style="margin-top:12px"><div class="info-card-title">⚠ Active Listings Ceiling Risk</div><div class="info-card-body">{arv.get("active_listings_ceiling_notes","Active listings at or below ARV detected.")}</div></div>'

    return f"""
<div class="section">
  <div class="section-header">4. ARV Calculation (As-Is / ARV / Wholesale)</div>
  <div class="section-body">
    {arv_rows}
    <div class="arv-row" style="background:#1a2332;color:white;padding:10px 12px;border-radius:4px;margin-top:8px">
      <span class="arv-label arv-final"><strong>Final ARV</strong></span>
      <span style="text-align:right">
        <span class="arv-value" style="color:#e67e22;font-size:18px">{fmt_dollar(final_arv)}</span>
        <span style="color:#a0aec0;font-size:11px;display:block">{conf_str}</span>
      </span>
    </div>
    {ceiling_flag}
  </div>
</div>"""


def build_value_tiers(data: dict) -> str:
    arv   = data.get("arv_calculation", {})
    offer = data.get("offer_analysis", {})
    ca    = data.get("comp_analysis", data.get("bucket_analysis", {}))
    final_arv = safe_float(arv.get("final_arv"))

    # Flipper profit analysis
    flipper_pct   = safe_float(offer.get("flipper_profit_target_pct", 0.20))
    flipper_target = round(final_arv * flipper_pct) if final_arv else None
    mid_rehab = data.get("rehab_scenario_matrix",{}).get("medium",{}).get("buffered_cost")

    # Wholesale anchor value (new: comp_analysis.wholesale / legacy: wholesale_anchor)
    wholesale = ca.get("wholesale", ca.get("wholesale_anchor", {}))
    anchor_val  = wholesale.get("anchor_value", wholesale.get("value"))
    anchor_src  = wholesale.get("source","").replace("_"," ").title()
    anchor_ppsf = arv.get("wholesale_anchor_ppsf")

    # As-Is (rental) PPSF — new: as_is_ppsf / legacy: base_ppsf
    rental_ppsf = arv.get("as_is_ppsf", arv.get("base_ppsf"))
    rental_val  = safe_float(rental_ppsf) * safe_float(arv.get("subject_gla",0)) if rental_ppsf else None

    tiers = [
        {
            "header_color": "#e67e22",
            "title": "Tier 1 — Rehabbed (ARV)",
            "value": fmt_dollar(final_arv),
            "sub": "Fully renovated retail value",
            "mao_label": "Our MAO (Rehabbed)",
            "mao": fmt_dollar(offer.get("conservative_mao")),
            "stretch": fmt_dollar(offer.get("stretch_mao")),
        },
        {
            "header_color": "#2980b9",
            "title": "Tier 2 — Rental / As-Is",
            "value": fmt_dollar(rental_val),
            "sub": f"As-Is PPSF ({fmt_ppsf(rental_ppsf)}) × GLA",
            "mao_label": "Our MAO (Rental Tier)",
            "mao": fmt_dollar(offer.get("rental_tier_mao")),
            "stretch": "—",
        },
        {
            "header_color": "#1a2332",
            "title": "Tier 3 — Investor Buy Price",
            "value": fmt_dollar(anchor_val),
            "sub": anchor_src + (f" · {fmt_ppsf(anchor_ppsf)}/SF" if anchor_ppsf else ""),
            "mao_label": "Our MAO (Wholesale Tier)",
            "mao": fmt_dollar(offer.get("wholesale_tier_mao")),
            "stretch": "—",
        },
    ]

    tier_cards = "".join(f"""
<div class="tier-card">
  <div class="tier-header" style="background:{t['header_color']}">{t['title']}</div>
  <div class="tier-body">
    <div class="tier-value" style="color:{t['header_color']}">{t['value']}</div>
    <div style="font-size:11px;color:#95a5a6;margin-bottom:10px">{t['sub']}</div>
    <div class="tier-mao">{t['mao_label']}: <strong>{t['mao']}</strong></div>
    {'<div class="tier-mao">Stretch Ceiling: <strong>' + t['stretch'] + '</strong></div>' if t['stretch'] != '—' else ''}
  </div>
</div>""" for t in tiers)

    flipper_box = ""
    if flipper_target and final_arv:
        selling_costs = round(final_arv * 0.09)
        implied_max_buy = round(final_arv - flipper_target - (mid_rehab or 0) - selling_costs)
        dollar_check_pass = (flipper_target >= (mid_rehab or 0)) if mid_rehab else None
        dollar_check_str = ""
        if dollar_check_pass is not None:
            if dollar_check_pass:
                dollar_check_str = f'<span style="color:#27ae60">✓ Dollar check passes (${flipper_target:,.0f} profit ≥ ${mid_rehab:,.0f} rehab)</span>'
            else:
                dollar_check_str = f'<span style="color:#e74c3c">✗ Dollar check fails — flipper profit ${flipper_target:,.0f} &lt; rehab cost ${mid_rehab:,.0f}</span>'

        flipper_box = f"""
<div class="info-card dark" style="margin-top:16px">
  <div class="info-card-title">Flipper Profit Model ({int(flipper_pct*100)}% of ARV)</div>
  <div class="info-card-body">
    ARV {fmt_dollar(final_arv)} − {int(flipper_pct*100)}% profit target {fmt_dollar(flipper_target)}
    − est. rehab {fmt_dollar(mid_rehab)} − selling costs {fmt_dollar(selling_costs)}
    = flipper's implied max buy <strong>{fmt_dollar(implied_max_buy)}</strong><br>
    <span style="font-size:11px;margin-top:4px;display:block">{dollar_check_str}</span>
  </div>
</div>"""

    return f"""
<div class="section">
  <div class="section-header">5. Value Tier Analysis</div>
  <div class="section-body">
    <div class="tier-grid">{tier_cards}</div>
    {flipper_box}
  </div>
</div>"""


def build_comps_table(data: dict) -> str:
    comps = data.get("comps", [])

    # ── No-comps guardrail: flag possible bad-area / non-residential zip ──
    if not comps:
        zip_code = data.get("subject_property", {}).get("zip", "—")
        return f"""
<div class="section">
  <div class="section-header dark">6. Comparable Sales</div>
  <div class="section-body">
    <div style="background:#fdf2f2;border:2px solid #e74c3c;border-radius:6px;padding:16px 20px">
      <div style="font-size:15px;font-weight:700;color:#c0392b;margin-bottom:6px">
        🚫 No Comparable Sales Returned
      </div>
      <div style="font-size:13px;color:#2c3e50;line-height:1.5">
        Zero comps came back from the zip-only filter for <strong>{zip_code}</strong>.
        This is a serious signal. Likely explanations:
      </div>
      <ul style="font-size:12px;color:#4a5568;margin-top:8px;margin-left:18px;line-height:1.7">
        <li><strong>Bad-area flag</strong> — very low transaction volume (inner-city pocket, rural, non-residential zone).</li>
        <li><strong>Zip is too narrow</strong> — try widening to full city or 3–5 mile radius.</li>
        <li><strong>Data source miss</strong> — Redfin/Zillow may not cover this submarket; cross-check SiftMap MLS feed.</li>
        <li><strong>Subject is an outlier</strong> — unusual property type (commercial, vacant land, mobile) with no SFR comps nearby.</li>
      </ul>
      <div style="font-size:12px;color:#c0392b;margin-top:10px;font-weight:600">
        ⚠ Do not proceed with an MAO based on zero comps. Either widen the filter, pull drive-by photos,
        or pass on the deal until a credible ARV can be established.
      </div>
    </div>
  </div>
</div>"""

    rows = ""
    for comp in comps:
        # New schema: comp_type ('as_is' | 'arv' | 'wholesale'); legacy: bucket ('A' | 'B')
        comp_type = comp.get("comp_type")
        if not comp_type:
            legacy_bucket = comp.get("bucket", "A")
            comp_type = "arv" if legacy_bucket == "B" else "as_is"
        badge_map = {"arv": ("badge-arv", "ARV"), "wholesale": ("badge-wholesale", "WHLS"), "as_is": ("badge-as-is", "As-Is")}
        bkt_cls, bkt_label = badge_map.get(comp_type, ("badge-as-is", "As-Is"))
        is_flip = comp.get("is_flip", False)
        row_cls = "flip-row" if is_flip else ""
        prior = comp.get("prior_purchase_price")
        prior_date = str(comp.get("prior_purchase_date",""))[:7]
        prior_ppsf = comp.get("prior_purchase_ppsf")
        flip_note = f'<div style="font-size:10px;color:#e67e22;margin-top:2px">★ Bought {prior_date} for {fmt_dollar(prior)} ({fmt_ppsf(prior_ppsf)})</div>' if prior else ""

        dom = comp.get("days_on_market")
        dom_str = str(dom) if dom is not None else "—"
        dist = comp.get("distance_miles")
        dist_str = f"{dist:.2f}mi" if dist else "—"

        yr = comp.get('year_built')
        yr_str = str(yr) if yr is not None else "—"
        rows += f"""
<tr class="{row_cls}">
  <td>{comp.get('address','—')}<div style="font-size:10px;color:#95a5a6">{dist_str}</div></td>
  <td class="td-mono">{str(comp.get('sale_date',''))[:7]}</td>
  <td class="td-right td-mono">{fmt_dollar(comp.get('sale_price'))}</td>
  <td class="td-center">{fmt_num(comp.get('gla'))}</td>
  <td class="td-center">{yr_str}</td>
  <td class="td-center">{dom_str}</td>
  <td class="td-right td-mono">{fmt_ppsf(comp.get('ppsf'))}</td>
  <td class="td-center"><span class="badge {bkt_cls}">{bkt_label}</span>{flip_note}</td>
  <td class="td-center">{source_filter_badge(comp.get('source_filter'))}</td>
  <td class="td-center">{sub_type_badge(comp.get('sub_type'))}</td>
</tr>"""

    # Count comps by source for the legend
    from collections import Counter
    src_counts = Counter(c.get("source_filter") for c in comps)
    legend_bits = []
    for src, label in [("closest_sold","Closest Sold"),("size_matched","Size-Match"),
                       ("flip_pending","Flip/Pending"),("cash_entity","Cash Entity"),
                       ("pending_invest","Portfolio Owner")]:
        if src_counts.get(src, 0):
            legend_bits.append(f"{label} <strong>{src_counts[src]}</strong>")
    legend_line = " &nbsp;·&nbsp; ".join(legend_bits)

    return f"""
<div class="section section-comps">
  <div class="section-header dark">6. Comparable Sales</div>
  <div class="section-body" style="overflow-x:auto">
    <table>
      <colgroup>
        <col style="width:20%"><col style="width:7%"><col style="width:9%"><col style="width:7%">
        <col style="width:6%"><col style="width:6%"><col style="width:9%"><col style="width:8%">
        <col style="width:14%"><col style="width:14%">
      </colgroup>
      <thead><tr>
        <th>Address</th><th>Sold</th><th class="td-right">Price</th><th class="td-center">GLA</th>
        <th class="td-center">Yr</th><th class="td-center">DOM</th>
        <th class="td-right">$/SF</th><th class="td-center">Type</th>
        <th class="td-center">Source</th>
        <th class="td-center">Sub-Type</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>
    <div style="margin-top:10px;font-size:11px;color:#7f8c8d;line-height:1.6">
      <strong>Source breakdown:</strong> {legend_line}<br>
      ★ Orange rows = confirmed flip activity (pre-flip purchase price shown).
      As-Is = unrenovated/rental comps. ARV = renovated/retail comps. WHLS = investor acquisitions.<br>
      <em>Source filters:</em>
      <span style="color:#2c3e50">Closest Sold</span> = Sweep 1 radius-based ·
      <span style="color:#16a085">Size-Match</span> = Sweep 2 within 1.5 mi ·
      <span style="color:#e67e22">Flip/Pending</span> = SiftMap investor activity ·
      <span style="color:#2980b9">Cash Entity</span> = SiftMap cash LLC buyer ·
      <span style="color:#8e44ad">Portfolio Owner</span> = SiftMap 3+ property owner.
    </div>
  </div>
</div>"""


def build_seller_gap(data: dict) -> str:
    offer = data.get("offer_analysis", {})
    arv   = data.get("arv_calculation", {})
    signal = offer.get("seller_gap_signal", "unknown")
    gap_pct = offer.get("seller_gap_pct")
    gap_dollars = offer.get("seller_gap_dollars")
    as_is = arv.get("as_is_value")

    signal_config = {
        "green":   ("#f0faf5", "#27ae60", "🟢 Green — Deal is at or below our number",
                    "Move to contract immediately. Do not overthink it."),
        "yellow":  ("#fdfaf0", "#f39c12", "🟡 Yellow — Gap is closeable",
                    "Set the appointment. Go in person. Walk them through as-is value with the calculator open."),
        "red":     ("#fdf2f2", "#e74c3c", "🔴 Red — Significant gap",
                    "Do not set appointment yet. Add to follow-up. Educate seller on as-is value first."),
        "unknown": ("#f8f9fa", "#7f8c8d", "⬜ Unknown — Seller asking price not provided", "Enter seller asking price to calculate gap."),
    }
    bg, color, label, action = signal_config.get(signal, signal_config["unknown"])

    gap_display = f"{gap_pct:.1f}%" if gap_pct is not None else "—"

    as_is_box = ""
    if as_is:
        as_is_box = f"""
<div class="info-card" style="margin-bottom:16px">
  <div class="info-card-title">As-Is Value (Seller Framing Tool)</div>
  <div class="info-card-body">
    <strong style="font-size:18px;color:#e67e22">{fmt_dollar(as_is)}</strong><br>
    <span style="font-size:12px">ARV {fmt_dollar(arv.get('final_arv'))} − Est. Rehab (mid-scenario) = <strong>{fmt_dollar(as_is)}</strong></span><br>
    <span style="font-size:11px;color:#7f8c8d;margin-top:4px;display:block">
      Use this number when the seller says "it's worth more than that" —
      this is what the property is worth <em>today, as-is</em>, to a retail buyer who is willing to take it on.
    </span>
  </div>
</div>"""

    return f"""
<div class="section">
  <div class="section-header green">7. As-Is Value &amp; Seller Gap Analysis</div>
  <div class="section-body">
    {as_is_box}
    <div class="gap-signal-box" style="background:{bg};border:2px solid {color}">
      <div class="gap-signal-pct" style="color:{color}">{gap_display}</div>
      <div class="gap-signal-detail">
        <div class="gap-signal-label" style="color:{color}">{label}</div>
        <div class="gap-signal-action">{action}</div>
        <div style="font-size:12px;color:#7f8c8d;margin-top:6px">
          Gap in dollars: {fmt_dollar(gap_dollars)} &nbsp;·&nbsp;
          Seller ask: {fmt_dollar(offer.get('seller_ask'))} &nbsp;·&nbsp;
          Adjusted MAO: {fmt_dollar(offer.get('adjusted_mao'))}
        </div>
      </div>
    </div>
  </div>
</div>"""


def build_rehab_section(data: dict) -> str:
    """
    Renders rehab as: Interior base ($/sf × GLA) + itemized CapEx stack (low/mid/high).
    Uses data['rehab_scenarios'] if present (Best/Likely/Worst), else falls back to legacy matrix.
    """
    scenarios = data.get("rehab_scenarios", {})
    capex_breakdown = data.get("capex_breakdown", {})
    gla = data.get("subject_property",{}).get("gla", 0)
    capex = data.get("capex_assessment",{})
    unknown_systems = [s for s in ["roof","hvac","water_heater","plumbing","electrical"]
                       if capex.get(s,{}).get("condition") == "unknown"]
    flag_worst = len(unknown_systems) > 0

    # ── New scenario cards: Best / Likely / Worst, each with interior + capex stack ──
    order = [("best","#27ae60","Best Case"), ("likely","#f39c12","Likely Case"), ("worst","#e74c3c","Worst Case")]
    scenario_cards = ""
    for key, color, default_label in order:
        sc = scenarios.get(key, {})
        if not sc:
            continue
        label = sc.get("label", default_label)
        interior_ppsf = sc.get("interior_ppsf")
        interior_buf  = sc.get("interior_buffered")
        capex_buf     = sc.get("capex_buffered")
        capex_total   = sc.get("capex_total")
        total_buf     = sc.get("total_buffered")
        total_eff     = sc.get("total_ppsf_effective")
        desc          = sc.get("desc","")
        items = sc.get("capex_items", {})

        recommended_flag = " ★ RECOMMENDED" if (key == "worst" and flag_worst) else ""
        border = "border-color:#e74c3c;border-width:2px" if (key == "worst" and flag_worst) else ""

        capex_lines = ""
        for ckey, it in items.items():
            if it.get("cost", 0) == 0 and ckey != "junk_removal":
                continue
            capex_lines += (
                f'<div class="scenario-row" style="font-size:11px;padding:2px 0">'
                f'<span class="lbl">{it.get("label","?")}</span>'
                f'<span class="val td-mono">{fmt_dollar(it.get("cost"))}</span>'
                f'</div>'
            )

        scenario_cards += f"""
<div class="scenario-card" style="{border}">
  <div class="scenario-name" style="color:{color}">{label}{recommended_flag}</div>
  <div class="scenario-ppsf" style="font-size:11px">${interior_ppsf}/sf interior · {sc.get('capex_tier','mid')}-range capex · 10% buffer</div>
  <div class="scenario-cost">{fmt_dollar(total_buf)}</div>
  <div style="font-size:10px;color:#95a5a6;margin-top:2px">effective ${total_eff}/sf all-in</div>

  <hr class="divider" style="margin:8px 0">
  <div class="scenario-row" style="font-weight:700"><span class="lbl">Interior ({interior_ppsf}/sf)</span><span class="val td-mono">{fmt_dollar(interior_buf)}</span></div>
  <div class="scenario-row" style="font-weight:700;color:#8e44ad"><span class="lbl">+ CapEx stack</span><span class="val td-mono">{fmt_dollar(capex_buf)}</span></div>
  <div style="background:#f8f9fa;padding:6px 8px;margin-top:4px;border-radius:3px">
    {capex_lines}
  </div>
  <div style="font-size:10px;color:#95a5a6;margin-top:6px">{desc}</div>
</div>"""

    # ── CapEx ranges reference table ──
    ranges_table = ""
    items_ref = capex_breakdown.get("items", {})
    if items_ref:
        ranges_rows = ""
        for key, rng in items_ref.items():
            cond = (capex.get(key,{}) or {}).get("condition","unknown")
            cond_badge = condition_badge(cond)
            ranges_rows += (
                f'<tr>'
                f'<td>{rng.get("label","?")}</td>'
                f'<td class="td-right td-mono">{fmt_dollar(rng.get("low"))}</td>'
                f'<td class="td-right td-mono"><strong>{fmt_dollar(rng.get("mid"))}</strong></td>'
                f'<td class="td-right td-mono">{fmt_dollar(rng.get("high"))}</td>'
                f'<td class="td-center">{cond_badge}</td>'
                f'</tr>'
            )
        ranges_rows += (
            f'<tr><td>Junk / Estate Cleanout</td>'
            f'<td class="td-right td-mono">{fmt_dollar(capex_breakdown.get("junk_flat", 2000))}</td>'
            f'<td class="td-right td-mono">{fmt_dollar(capex_breakdown.get("junk_flat", 2000))}</td>'
            f'<td class="td-right td-mono">{fmt_dollar(capex_breakdown.get("junk_flat", 2000))}</td>'
            f'<td class="td-center"><span class="badge" style="background:#95a5a6">Fixed</span></td></tr>'
        )
        ranges_table = f"""
<div style="margin-top:18px">
  <div style="font-weight:700;font-size:13px;margin-bottom:8px">CapEx Replacement Cost Ranges (FL market)</div>
  <table>
    <thead><tr><th>System</th><th class="td-right">Low</th><th class="td-right">Mid</th><th class="td-right">High</th><th class="td-center">Condition</th></tr></thead>
    <tbody>{ranges_rows}</tbody>
  </table>
  <div style="font-size:11px;color:#7f8c8d;margin-top:6px">
    CapEx is ADDITIVE to interior rehab $/sf. Unknown systems default to mid-range unless worst-case scenario is selected.
  </div>
</div>"""

    safeguard_banner = ""
    if flag_worst:
        safeguard_banner = f"""
<div class="info-card yellow" style="margin-top:14px">
  <div class="info-card-title">⚠ Worst-Case Active — Unknown CapEx</div>
  <div class="info-card-body">
    {len(unknown_systems)} system{'s' if len(unknown_systems)!=1 else ''} unknown ({', '.join(unknown_systems)}). Underwriting defaults to Worst Case until inspection data is entered in CRM custom fields.
    Lead manager can unlock Likely scenario by confirming 3+ systems insurable.
  </div>
</div>"""

    return f"""
<div class="section">
  <div class="section-header" style="background:#8e44ad">8. Rehab Breakdown — Interior + CapEx Stack</div>
  <div class="section-body">
    <div style="font-size:12px;color:#7f8c8d;margin-bottom:14px">
      Each scenario separates <strong>interior rehab ($/sf)</strong> from <strong>CapEx line items</strong>.
      Interior $/sf covers paint, flooring, kitchen/bath, trim. CapEx covers system replacements (roof, HVAC, water heater, plumbing, electrical). Totals include 10% contingency.
    </div>
    <div class="scenario-grid">{scenario_cards}</div>
    {ranges_table}
    {safeguard_banner}
  </div>
</div>"""


def build_holding_costs(data: dict) -> str:
    hc    = data.get("holding_costs", {})
    offer = data.get("offer_analysis", {})
    arv   = safe_float(data.get("arv_calculation",{}).get("final_arv"))

    apr_pct          = hc.get("financing_apr", 0.12)
    points_pct       = hc.get("points_pct", 0.02)
    buy_title_pct    = hc.get("buy_title_pct", 0.015)
    sell_pct         = hc.get("sell_pct", hc.get("selling_costs_pct", 0.09))
    loan_amount      = hc.get("loan_amount")
    hold_months      = hc.get("hold_period_months")
    monthly_carry    = hc.get("monthly_carrying_base", hc.get("monthly_carrying_cost"))
    monthly_interest = hc.get("monthly_interest", hc.get("monthly_financing_cost"))
    monthly_total    = hc.get("monthly_total")
    total_carrying   = hc.get("total_carrying_cost")
    buy_title_fee    = hc.get("buy_title_fee")
    points_fee       = hc.get("points_fee")
    buy_closing      = hc.get("buy_closing_total")
    sell_closing     = hc.get("sell_closing_total")
    deal_cycle_total = hc.get("total_deal_cycle_cost")

    # Bucket 1: Buy Closing
    bucket1_rows = [
        (f"Title Fee ({buy_title_pct*100:.1f}% × purchase, hard-money buy)", fmt_dollar(buy_title_fee)),
        (f"Origination Points ({int(points_pct*100)}% × loan)",              fmt_dollar(points_fee)),
        ("<strong>Buy Closing Subtotal</strong>",                             f"<strong>{fmt_dollar(buy_closing)}</strong>"),
    ]
    # Bucket 2: Carrying (monthly × hold)
    bucket2_rows = [
        ("Loan Amount (purchase + rehab)",                                    fmt_dollar(loan_amount)),
        ("Hold Period",                                                       f"{hc.get('rehab_period_months',3)} mo rehab + {hc.get('dom_based_sell_months','?')} mo sell = <strong>{hold_months} months</strong>"),
        ("Monthly: Tax + Insurance + Utilities",                              fmt_dollar(monthly_carry)),
        (f"Monthly: Interest ({int(apr_pct*100)}% APR / 12 × loan)",          fmt_dollar(monthly_interest)),
        ("<strong>Monthly Total (carrying + interest)</strong>",              f"<strong>{fmt_dollar(monthly_total)}/mo</strong>"),
        ("<strong>Total Carrying Cost</strong>",                              f"<strong>{fmt_dollar(total_carrying)}</strong>"),
    ]
    # Bucket 3: Sell Closing
    bucket3_rows = [
        (f"Title + Commissions ({int(sell_pct*100)}% × ARV)",                 fmt_dollar(round(arv * sell_pct) if arv else None)),
        ("<strong>Sell Closing Subtotal</strong>",                            f"<strong>{fmt_dollar(sell_closing)}</strong>"),
    ]
    def render_block(title, rows):
        rs = "".join(
            f'<div class="hc-row"><span class="hc-label">{lbl}</span><span class="hc-value">{val}</span></div>'
            for lbl, val in rows
        )
        return f'<div style="margin-top:14px"><div style="font-weight:700;color:#34495e;border-bottom:2px solid #ecf0f1;padding-bottom:4px;margin-bottom:6px">{title}</div>{rs}</div>'

    hc_rows = (
        render_block("① Buy Closing (one-time at acquisition)", bucket1_rows)
        + render_block("② Carrying (monthly × hold period — financing IS carrying)", bucket2_rows)
        + render_block("③ Sell Closing (one-time at disposition)", bucket3_rows)
    )

    total_hold = safe_float(deal_cycle_total)
    flip_profit = safe_float(offer.get("flip_net_profit"))
    flip_roi    = offer.get("flip_roi_pct")

    return f"""
<div class="section">
  <div class="section-header dark">10. Holding Cost Analysis</div>
  <div class="section-body">
    {hc_rows}
    <div class="hc-row" style="margin-top:14px;padding-top:8px;border-top:3px solid #2c3e50">
      <span class="hc-label"><strong>TOTAL DEAL-CYCLE COST (① + ② + ③)</strong></span>
      <span class="hc-value" style="color:#e74c3c;font-weight:800;font-size:18px">{fmt_dollar(total_hold)}</span>
    </div>
    <hr class="divider">
    <div class="two-col" style="margin-top:12px">
      <div class="info-card {'green' if flip_profit and flip_profit >= 30000 else 'red'}">
        <div class="info-card-title">Flip Net Profit</div>
        <div style="font-size:22px;font-weight:800">{fmt_dollar(offer.get('flip_net_profit'))}</div>
        <div style="font-size:12px;color:#7f8c8d">ROI: {fmt_pct(flip_roi)} &nbsp;·&nbsp; Min: $30,000 or 20% ARV</div>
      </div>
      <div class="info-card dark">
        <div class="info-card-title">Wholesale Fee @ MAO</div>
        <div style="font-size:22px;font-weight:800;color:#e67e22">$15,000</div>
        <div style="font-size:12px;color:#7f8c8d">Minimum guaranteed fee at conservative MAO</div>
      </div>
    </div>
  </div>
</div>"""


def build_flipper_margin_matrix(data: dict) -> str:
    """
    New section: shows Flipper Max Buy at each rehab scenario × each target net profit.
    Also shows Market Ceiling (from pre-flip comps) for comparison.
    """
    fma = data.get("flipper_margin_analysis", {})
    wes = data.get("wholesale_exit_summary", {})
    matrix = fma.get("matrix", {})
    if not matrix:
        return ""

    targets = fma.get("targets", [30000, 40000, 50000])
    market_ceiling = wes.get("market_ceiling")

    order = [("best","#27ae60","Best"), ("likely","#f39c12","Likely"), ("worst","#e74c3c","Worst")]
    rows_html = ""
    for key, color, label in order:
        row = matrix.get(key, {})
        if not row: continue
        rehab = row.get("rehab")
        cells = ""
        for tgt in targets:
            val = row.get(f"net_{tgt}")
            # highlight cells above/below market ceiling
            is_above_market = val and market_ceiling and val > market_ceiling
            style = "color:#27ae60;font-weight:700" if is_above_market else "color:#2c3e50"
            cells += f'<td class="td-right td-mono" style="{style}">{fmt_dollar(val)}</td>'
        rows_html += f"""
<tr>
  <td><span style="color:{color};font-weight:700">{label}</span> · <span style="font-size:11px;color:#7f8c8d">{row.get('rehab_label','')}</span></td>
  <td class="td-right td-mono">{fmt_dollar(rehab)}</td>
  {cells}
</tr>"""

    tgt_headers = "".join(f'<th class="td-right">@ ${t/1000:.0f}K net</th>' for t in targets)

    # Wholesale Exit summary
    rec_key  = wes.get("recommended_scenario", "worst")
    rec_exit = wes.get("recommended_exit", {})
    cap_reason = rec_exit.get("capped_by", "?")

    ceiling_cards = ""
    for key, color, label in order:
        scenario = wes.get(key, {})
        if not scenario: continue
        px = scenario.get("price")
        cap = scenario.get("capped_by","?")
        highlight = key == rec_key
        ceiling_cards += f"""
<div class="detail-item" style="{'border:2px solid #e74c3c;padding:8px' if highlight else 'padding:8px'}">
  <div class="detail-label" style="color:{color}">{label} Scenario{' ★' if highlight else ''}</div>
  <div class="detail-value">{fmt_dollar(px)}</div>
  <div style="font-size:10px;color:#95a5a6">capped by: {cap}</div>
</div>"""

    return f"""
<div class="section">
  <div class="section-header" style="background:#16a085">9. Flipper-Margin Analysis &amp; Wholesale Exit</div>
  <div class="section-body">
    <div style="font-size:13px;color:#2c3e50;margin-bottom:14px">
      This answers: <em>what's the MOST a flipper will pay us, and still net their target profit?</em>
      The flipper absorbs rehab, holding, buying, and selling costs. Each cell is the purchase price that clears the target net after all those costs.
    </div>

    <table style="margin-bottom:20px">
      <thead><tr>
        <th>Rehab Scenario</th>
        <th class="td-right">Rehab + CapEx</th>
        {tgt_headers}
      </tr></thead>
      <tbody>{rows_html}</tbody>
    </table>

    <div style="font-size:11px;color:#7f8c8d;margin-bottom:16px">
      Green-bold = flipper could pay MORE than the market ceiling. Numbers shown are the flipper's max buy price, not our MAO.
    </div>

    <hr class="divider">
    <div style="font-weight:700;font-size:14px;margin:14px 0 8px">Wholesale Exit Recommendations</div>
    <div style="font-size:12px;color:#7f8c8d;margin-bottom:10px">
      Wholesale Exit = <strong>min(Market Ceiling, Flipper-Margin @ $30K net)</strong> — the tighter of the two.
      Market Ceiling = <strong>{fmt_dollar(market_ceiling)}</strong> (median pre-flip PPSF × GLA, {wes.get('market_ceiling_comp_count','?')} comps).
    </div>
    <div class="three-col">
      {ceiling_cards}
    </div>
  </div>
</div>"""


def build_offer_section(data: dict) -> str:
    """
    New offer ladder: shows max/target/aggressive offer to seller based on our fee tier.
    Opening = Aggressive (lowball), Walk-Away = Max (min fee protected).
    """
    offer  = data.get("offer_analysis", {})
    ladder = data.get("offer_ladder", {})
    wes    = data.get("wholesale_exit_summary", {})
    arv    = safe_float(data.get("arv_calculation",{}).get("final_arv"))
    encumb = ladder.get("encumbrances", 0)

    rec_key = ladder.get("recommended_scenario", "worst")
    ladders = ladder.get("ladders", {})
    rec_ladder = ladders.get(rec_key, {})
    exit_price = rec_ladder.get("exit_price")

    adj = ladder.get("adjusted", {})
    # New keys (gross offer) — fall back to legacy *_after_debts for old reports.
    walk_away        = adj.get("max_offer")        or adj.get("max_offer_after_debts")
    target_adj       = adj.get("target_offer")     or adj.get("target_offer_after_debts")
    aggressive_adj   = adj.get("aggressive_offer") or adj.get("aggressive_offer_after_debts")
    opening          = ladder.get("opening_offer")
    seller_ask       = safe_float(offer.get("seller_ask"))
    seller_net       = ladder.get("seller_net", {}) or {}

    fee_tiers = ladder.get("fee_tiers", {})
    exit_mode = (ladder.get("exit_mode") or "wholesale").lower()
    flip_mode = exit_mode == "flip"

    # ── Offer Ladder Table ──
    if flip_mode:
        fee_label_prefix = "Net flip target"
        max_note = "Most we can offer. Above this, flip nets less than our minimum."
    else:
        fee_label_prefix = "Our fee"
        max_note = "Most we can offer. Above this, the assignment doesn't clear our minimum."

    rows = [
        ("🟢 Aggressive Open",       aggressive_adj, seller_net.get("aggressive"), f"{fee_label_prefix} = ${fee_tiers.get('aggressive',50000)/1000:.0f}K",  f"Biggest payday for us. Use if the seller hasn't anchored a price. Leaves us room to come up."),
        ("🟡 Target Offer",           target_adj,    seller_net.get("target"),     f"{fee_label_prefix} = ${fee_tiers.get('target',30000)/1000:.0f}K",      f"Sweet spot. Typical margin we hold on a probate deal."),
        ("🔴 Max Offer (Walk-Away)",  walk_away,     seller_net.get("max"),        f"{fee_label_prefix} = ${fee_tiers.get('min',15000)/1000:.0f}K",         max_note),
    ]

    show_net_col = bool(encumb)
    ladder_rows_html = ""
    for label, val, net_val, fee_note, reasoning in rows:
        net_cell = (
            f'<td class="td-right td-mono" style="color:#34495e;font-size:13px">{fmt_dollar(net_val)}</td>'
            if show_net_col else ""
        )
        ladder_rows_html += f"""
<tr>
  <td><strong>{label}</strong></td>
  <td class="td-right td-mono"><strong style="font-size:16px">{fmt_dollar(val)}</strong></td>
  {net_cell}
  <td class="td-mono" style="color:#7f8c8d">{fee_note}</td>
  <td style="font-size:11px;color:#7f8c8d">{reasoning}</td>
</tr>"""

    # ── Spectrum bar: Opening → Target → Walk-Away → Exit Price → Market Ceiling → ARV ──
    market_ceiling = wes.get("market_ceiling")
    ceiling = max(safe_float(arv), safe_float(seller_ask), safe_float(market_ceiling) * 1.2)
    if not ceiling: ceiling = 1

    def pct_of(val):
        return max(0, min(100, round(safe_float(val) / ceiling * 100, 1))) if ceiling else 0

    markers = [
        (opening,        "Opening",       "#27ae60"),
        (target_adj,     "Target",        "#f39c12"),
        (walk_away,      "Walk-Away",     "#e67e22"),
        (exit_price,     "Wholesale Exit","#2c3e50"),
        (market_ceiling, "Mkt Ceiling",   "#16a085"),
        (seller_ask if seller_ask else None, "Seller Ask", "#e74c3c"),
        (arv,            "ARV",           "#8e44ad"),
    ]
    marker_html = ""
    for val, lbl, color in markers:
        if not val: continue
        pct = pct_of(val)
        marker_html += f'<div style="position:absolute;left:{pct}%;transform:translateX(-50%);top:0;bottom:0;width:2px;background:{color}"></div>'
        marker_html += f'<div class="spec-marker" style="position:absolute;left:{pct}%;transform:translateX(-50%);top:36px;min-width:80px;text-align:center"><strong style="color:{color};display:block">{fmt_dollar(val)}</strong><span style="font-size:10px;color:#7f8c8d">{lbl}</span></div>'

    # ── Legacy MAO Reference (for audit trail) ──
    legacy_rows = [
        ("Legacy ARV×70% MAO (Full Gut)", fmt_dollar(offer.get("conservative_mao")), "ARV × 70% − rehab − $15K"),
        ("Rental-Tier MAO",               fmt_dollar(offer.get("rental_tier_mao")),  "Rental val × 70% − lipstick − $15K"),
        ("Market Ceiling − $15K fee",     fmt_dollar(offer.get("wholesale_tier_mao")), "Market Ceiling minus min fee"),
    ]
    legacy_html = "".join(
        f'<tr><td style="font-size:12px">{lbl}</td><td class="td-right td-mono" style="font-size:12px">{val}</td><td style="font-size:10px;color:#95a5a6">{note}</td></tr>'
        for lbl, val, note in legacy_rows
    )

    encumb_note = (
        f" <span style='color:#7f8c8d;font-size:12px'>"
        f"Seller carries {fmt_dollar(encumb)} in encumbrances (mortgage/liens) — paid off from their proceeds at closing, not deducted from our offer."
        f"</span>"
    ) if encumb else ""

    if flip_mode:
        exit_value = walk_away  # in flip mode, the walk-away IS the max exit
        exit_intro = (
            f"Exit = <strong>Retail Flip</strong>. Walk-Away Price = <strong>{fmt_dollar(exit_value)}</strong> "
            f"(worst-case rehab + $30K min flip net). Our offer to seller = Flip Walk-Away − net profit target.{encumb_note}"
        )
    else:
        exit_intro = (
            f"Wholesale Exit = <strong>{fmt_dollar(exit_price)}</strong> "
            f"({rec_key} scenario, capped by {rec_ladder.get('capped_by', wes.get('recommended_exit',{}).get('capped_by','?'))}). "
            f"Our offer to seller = Exit − our assignment fee.{encumb_note}"
        )

    if flip_mode:
        footnote = (
            "When lead manager confirms CapEx conditions (roof / HVAC / electrical), re-run this report. "
            "Likely-case rehab (vs worst-case) could lift Walk-Away by roughly $15K–$25K."
        )
        walkaway_tail = "minimum flip net disappears"
    else:
        # If working with worst-case rehab, show what Walk-Away looks like under
        # likely-case (after CapEx is confirmed).
        if rec_key == "worst":
            likely_exit = ladders.get("likely", {}).get("exit_price", 0)
            likely_lift = max(0, likely_exit - fee_tiers.get("min", 15000))
        else:
            likely_lift = walk_away
        footnote = (
            f"When lead manager confirms CapEx conditions, re-run this report. "
            f"A Likely-case scenario lifts Walk-Away to about <strong>{fmt_dollar(likely_lift)}</strong>."
        )
        walkaway_tail = "minimum fee disappears"

    net_header_cell = '<th class="td-right">Seller Net</th>' if encumb else ""
    net_note = (
        f'<div style="font-size:11px;color:#7f8c8d;margin-top:6px">'
        f'"Seller Net" = Offer − {fmt_dollar(encumb)} encumbrances paid off at closing via title. '
        f'Our offer price is the gross contract price — the mortgage payoff comes out of the seller\'s proceeds, not ours.'
        f'</div>'
    ) if encumb else ""

    return f"""
<div class="section">
  <div class="section-header">11. Offer Ladder to Seller</div>
  <div class="section-body">
    <div style="font-size:13px;color:#2c3e50;margin-bottom:14px">{exit_intro}</div>

    <table style="margin-bottom:20px">
      <thead><tr><th>Offer Tier</th><th class="td-right">Offer to Seller</th>{net_header_cell}<th>Our Fee</th><th>Playbook</th></tr></thead>
      <tbody>{ladder_rows_html}</tbody>
    </table>
    {net_note}

    <div class="info-card green">
      <div class="info-card-title">💡 Acquisitions Playbook</div>
      <div class="info-card-body">
        <strong>Open at {fmt_dollar(opening)}.</strong> Let the seller talk first — their anchor may be much higher or much lower than yours.
        Settle at or near {fmt_dollar(target_adj)} (target). Walk away if the seller pushes above {fmt_dollar(walk_away)} — that's where your {walkaway_tail}.<br>
        <span style="font-size:11px;color:#7f8c8d;margin-top:6px;display:inline-block">{footnote}</span>
      </div>
    </div>

    <div class="spectrum-label" style="margin-top:24px">Offer Spectrum</div>
    <div style="position:relative;height:32px;background:#e9ecef;border-radius:4px;margin-bottom:60px;page-break-inside:avoid;break-inside:avoid">
      <div style="position:absolute;inset:0;border-radius:4px;overflow:hidden">
        <div style="height:100%;background:linear-gradient(to right,#27ae60 0%,#f39c12 30%,#e67e22 50%,#16a085 70%,#8e44ad 100%)"></div>
      </div>
      {marker_html}
    </div>

    <hr class="divider">
    <div style="font-size:12px;color:#7f8c8d;margin:10px 0 6px"><strong>Reference — legacy MAO formulas</strong> (for audit, not primary):</div>
    <table style="margin-bottom:6px">
      <thead><tr><th style="font-size:11px">Formula</th><th class="td-right" style="font-size:11px">Result</th><th style="font-size:11px">Notes</th></tr></thead>
      <tbody>{legacy_html}</tbody>
    </table>
  </div>
</div>"""


def build_close_and_list(data: dict) -> str:
    offer = data.get("offer_analysis", {})
    cal   = data.get("close_and_list", {})
    if not offer.get("close_and_list_opportunity") or not cal:
        return ""

    net = offer.get("close_and_list_net")
    vs_wholesale = cal.get("vs_wholesale_fee")
    ca = data.get("comp_analysis", data.get("bucket_analysis", {}))
    as_is_bucket = ca.get("as_is", ca.get("bucket_a", ca.get("unrenovated", {})))
    as_is_ppsf = as_is_bucket.get("median_ppsf")
    gla = data.get("subject_property",{}).get("gla")
    list_price = cal.get("list_price") or (safe_float(as_is_ppsf) * safe_float(gla) if as_is_ppsf and gla else None)

    return f"""
<div class="section">
  <div class="section-header green">Close-and-List Opportunity</div>
  <div class="section-body">
    <div class="info-card green">
      <div class="info-card-title">📋 Close on this deal yourself and list as-is at As-Is value</div>
      <div class="info-card-body">
        Evidence in this market shows investors buying and relisting properties as-is,
        with other investors purchasing them. This could yield significantly more than a simple wholesale assignment.
      </div>
    </div>
    <div class="three-col" style="margin-top:14px">
      <div class="detail-item"><div class="detail-label">As-Is List Price</div><div class="detail-value" style="color:#e67e22">{fmt_dollar(list_price)}</div></div>
      <div class="detail-item"><div class="detail-label">Net Proceeds (after costs)</div><div class="detail-value" style="color:#27ae60">{fmt_dollar(net)}</div></div>
      <div class="detail-item"><div class="detail-label">vs. $15K Wholesale Fee</div><div class="detail-value">{f'{vs_wholesale:.1f}×' if vs_wholesale else '—'} multiple</div></div>
    </div>
    <div style="font-size:12px;color:#7f8c8d;margin-top:12px">Requires capital to close. Verify financing availability before committing to this path.</div>
  </div>
</div>"""


def _normalize_buyer_record(b: dict) -> dict:
    """Accept either the canonical buyer_finder.py shape
       ({entity, deal_count, addresses[], primary_strategy, median_ppsf, ...})
       or the renderer shape ({name, type, last_purchase_address, ...}) and
       return the renderer shape.

       This exists because the buyer_finder and the renderer were written
       against different field conventions. Rather than force every producer
       to remember the renderer's exact shape (and silently drop rows when
       they don't), we normalize at the render boundary."""
    # Already in renderer shape?
    if b.get("name") and ("last_purchase_address" in b or "last_purchase_price" in b):
        return b

    # Canonical buyer_finder.py shape → renderer shape
    if b.get("entity"):
        addrs = b.get("addresses") or []
        # Use first listed address as the representative "last purchase"
        first_addr = addrs[0] if addrs else None
        price_range = b.get("price_range")
        # If we only have a range, show the mid-point
        last_price = None
        if price_range and isinstance(price_range, (list, tuple)) and len(price_range) == 2:
            last_price = round((price_range[0] + price_range[1]) / 2) if all(price_range) else None
        return {
            "name":                  b["entity"],
            "type":                  (b.get("primary_strategy") or "").lower(),
            "tier":                  b.get("tier"),
            "last_purchase_address": first_addr,
            "last_purchase_date":    b.get("most_recent_date"),
            "last_purchase_price":   last_price,
            "last_purchase_ppsf":    b.get("median_ppsf"),
            "properties_in_area":    b.get("deal_count") or b.get("portfolio_size"),
            "notes":                 (
                f"{int((b.get('cash_ratio') or 0) * 100)}% cash"
                + (f" · {len(addrs)} addresses in sweep" if len(addrs) > 1 else "")
                + (f" · {b.get('portfolio_tag')}" if b.get("portfolio_tag") else "")
            ),
        }

    # Unknown shape — pass through and let the renderer fall back to dashes
    return b


def build_buyers_section(data: dict) -> str:
    raw_buyers = data.get("buyers", [])
    if not raw_buyers:
        return ""

    # Normalize across the two schemas buyer data arrives in (canonical
    # buyer_finder.py vs. hand-built underwriting JSONs).
    buyers = [_normalize_buyer_record(b) for b in raw_buyers]

    # Evidence-missing rows are no longer silently dropped. We render them
    # with grayed dashes so the buyer name still reaches dispositions — a
    # name alone is actionable (Sunbiz lookup, registered-agent outreach).
    # A visual note in the Notes column flags which rows need evidence.
    name_only_count = sum(
        1 for b in buyers
        if not (b.get("last_purchase_address") or "").strip() or (b.get("last_purchase_address") or "").strip() in ("—", "-")
    )

    rows = ""
    for b in buyers:
        type_cls = f"buyer-type-{(b.get('type') or '').lower()}"
        addr = (b.get('last_purchase_address') or '').strip()
        price_val = b.get('last_purchase_price')
        ppsf_val  = b.get('last_purchase_ppsf')
        if price_val == 0: price_val = None
        if ppsf_val == 0: ppsf_val = None
        props = b.get('properties_in_area')
        props_disp = props if (props not in (None, 0)) else '—'
        date_raw = str(b.get('last_purchase_date','') or '')[:7]
        date_disp = date_raw if date_raw else '—'

        # Missing-evidence flag (gray the row, add a note)
        missing_evidence = not addr or addr in ('—', '-')
        row_style = ' style="opacity:0.65"' if missing_evidence else ''
        addr_disp = addr if addr else '<span style="color:#b0b0b0;font-style:italic">name only — verify in Sunbiz</span>'
        notes = b.get('notes', '') or ''
        if missing_evidence and 'verify' not in notes.lower():
            notes = (notes + " · ").lstrip(" ·") + '<span style="color:#c97f10">⚠ no transaction evidence</span>'

        rows += f"""
<tr{row_style}>
  <td><strong>{b.get('name','—')}</strong></td>
  <td class="{type_cls}">{(b.get('type') or '—').title()}</td>
  <td>{addr_disp}</td>
  <td class="td-mono">{date_disp}</td>
  <td class="td-right td-mono">{fmt_dollar(price_val)}</td>
  <td class="td-right td-mono">{fmt_ppsf(ppsf_val)}</td>
  <td class="td-center">{props_disp}</td>
  <td style="font-size:11px;color:#7f8c8d">{notes}</td>
</tr>"""

    return f"""
<div class="section section-buyers">
  <div class="section-header dark">Recommended Potential Buyers</div>
  <div class="section-body" style="overflow-x:auto">
    <table>
      <colgroup>
        <col style="width:14%"><col style="width:8%"><col style="width:16%"><col style="width:7%">
        <col style="width:9%"><col style="width:8%"><col style="width:6%"><col style="width:32%">
      </colgroup>
      <thead><tr>
        <th>Entity / Buyer</th><th>Type</th><th>Last Purchase</th><th>Date</th>
        <th class="td-right">Price</th><th class="td-right">$/SF</th>
        <th class="td-center"># Props</th><th>Notes</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
</div>"""


def build_caveats(data: dict) -> str:
    caveats = data.get("caveats", [])
    if not caveats:
        caveats = ["No major flags identified. Proceed with standard due diligence."]

    items = "".join(f"<li>{c}</li>" for c in caveats)
    return f"""
<div class="section">
  <div class="section-header gray">Caveats &amp; Recommendations</div>
  <div class="section-body">
    <ul class="caveat-list">{items}</ul>
  </div>
</div>"""


def build_footer(data: dict) -> str:
    addr = data.get("subject_property",{}).get("address","")
    generated = datetime.now().strftime("%B %d, %Y at %I:%M %p")
    return f"""
<div class="footer">
  Florida Cash Real Estate &nbsp;·&nbsp; {addr} &nbsp;·&nbsp; Generated {generated}<br>
  This report is for internal underwriting use only. All figures are estimates subject to due diligence.
</div>
</div>
</body>
</html>"""


# ─── Main Renderer ────────────────────────────────────────────────────────────

def generate_html_report(data: dict, output_path: str):
    sections = [
        build_head(data),
        build_cover(data),
        build_kpi_strip(data),
        build_deal_snapshot(data),   # NEW — executive summary above section 1
        '<div style="padding:0 0">',   # wrapper for sections
        build_property_details(data),
        build_capex_section(data),
        build_property_debts(data),
        build_arv_section(data),
        build_value_tiers(data),
        build_comps_table(data),
        build_seller_gap(data),
        build_rehab_section(data),
        build_flipper_margin_matrix(data),
        build_holding_costs(data),
        build_offer_section(data),
    ]

    # Conditional sections
    cal = build_close_and_list(data)
    if cal:
        sections.append(cal)

    buyers = build_buyers_section(data)
    if buyers:
        sections.append(buyers)

    sections.append(build_caveats(data))
    sections.append('</div>')  # close wrapper
    sections.append(build_footer(data))

    html = "\n".join(sections)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Report generated: {output_path}")
    return output_path


# ─── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python render_html_report.py <deal.json> <output.html>")
        sys.exit(1)

    deal_json_path = sys.argv[1]
    output_path    = sys.argv[2]

    with open(deal_json_path, "r") as f:
        data = json.load(f)

    generate_html_report(data, output_path)
