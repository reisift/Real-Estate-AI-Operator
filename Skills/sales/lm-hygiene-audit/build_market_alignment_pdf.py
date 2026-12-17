#!/usr/bin/env python3
"""
build_market_alignment_pdf.py — produce the Lead-to-Market Alignment Report.

Cross-references our LM + Acq leads against the FCRE market analysis (top 3 ZIPs
and top 10 neighborhoods per county). Highlights the high-leverage subset of
our pipeline that sits in priority zones — the records most worth deep focus.

Inputs:
  /tmp/market_top_data_full.json     (top ZIPs + neighborhoods per county)
  /tmp/lead_market_alignment.json    (our lead counts per zip / neighborhood)

Output:
  Administrative/QA/Resources/audits/Lead-Market-Alignment-Report-2026-04-28.pdf
"""
from __future__ import annotations
import json
from datetime import date
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak,
    Table, TableStyle,
)

# ── FCRE brand palette ───────────────────────────────────────────────────────
NAVY    = HexColor("#1a2332")
SLATE   = HexColor("#2c3e50")
ORANGE  = HexColor("#e67e22")
GREEN   = HexColor("#27ae60")
RED     = HexColor("#e74c3c")
YELLOW  = HexColor("#f39c12")
LIGHTBG = HexColor("#f0f2f5")
GRAY    = HexColor("#7f8c8d")
LIGHTGRAY = HexColor("#e8eaed")
TEXT    = HexColor("#222b35")

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
OUT = FCRE_ROOT / "Administrative/QA/Resources/audits/Lead-Market-Alignment-Report-2026-04-28.pdf"

# ── Styles ────────────────────────────────────────────────────────────────────
sample = getSampleStyleSheet()
S_TITLE     = ParagraphStyle("title",     parent=sample["Title"],     fontName="Helvetica-Bold", fontSize=26, leading=30, textColor=white,  alignment=TA_LEFT, spaceAfter=8)
S_SUBTITLE  = ParagraphStyle("subtitle",  parent=sample["Normal"],    fontName="Helvetica",      fontSize=13, leading=17, textColor=HexColor("#a0aec0"), alignment=TA_LEFT, spaceAfter=4)
S_H1        = ParagraphStyle("h1",        parent=sample["Heading1"],  fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=NAVY,    spaceBefore=14, spaceAfter=10)
S_H2        = ParagraphStyle("h2",        parent=sample["Heading2"],  fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=SLATE,   spaceBefore=10, spaceAfter=6)
S_BODY      = ParagraphStyle("body",      parent=sample["Normal"],    fontName="Helvetica",      fontSize=10.5, leading=15, textColor=TEXT,  spaceAfter=6)
S_LEAD      = ParagraphStyle("lead",      parent=S_BODY,              fontSize=11.5, leading=17,  textColor=SLATE)
S_KICKER    = ParagraphStyle("kicker",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=9, leading=11,  textColor=ORANGE, spaceAfter=2, alignment=TA_LEFT)
S_SECTION_W = ParagraphStyle("secw",      parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=white,  alignment=TA_LEFT)
S_FOOT      = ParagraphStyle("foot",      parent=sample["Normal"],    fontName="Helvetica",      fontSize=8, leading=11,  textColor=GRAY,  alignment=TA_LEFT)
S_KPI_NUM   = ParagraphStyle("kpinum",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=NAVY,   alignment=TA_LEFT)
S_KPI_LBL   = ParagraphStyle("kpilbl",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=8, leading=10,  textColor=GRAY,   alignment=TA_LEFT)


# ── Helpers ───────────────────────────────────────────────────────────────────

def section_header(text, color=NAVY):
    t = Table([[Paragraph(f'<font color="white"><b>{text}</b></font>', S_SECTION_W)]],
              colWidths=[7.0*inch])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), color),
        ("LEFTPADDING", (0,0), (-1,-1), 14),
        ("RIGHTPADDING", (0,0), (-1,-1), 14),
        ("TOPPADDING", (0,0), (-1,-1), 9),
        ("BOTTOMPADDING", (0,0), (-1,-1), 9),
    ]))
    return t


def kpi_card(value, label, color=NAVY, width=1.7*inch):
    hex_str = "#" + color.hexval()[2:].zfill(6)
    inner = Table([
        [Paragraph(f'<font color="{hex_str}"><b>{value}</b></font>', S_KPI_NUM)],
        [Paragraph(label.upper(), S_KPI_LBL)],
    ], colWidths=[width-0.2*inch])
    inner.setStyle(TableStyle([("LEFTPADDING",(0,0),(-1,-1),0),("RIGHTPADDING",(0,0),(-1,-1),0),
                                ("TOPPADDING",(0,0),(-1,-1),0),("BOTTOMPADDING",(0,0),(-1,-1),0)]))
    outer = Table([[inner]], colWidths=[width])
    outer.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), white),
        ("BOX", (0,0), (-1,-1), 0.6, LIGHTGRAY),
        ("LEFTPADDING", (0,0), (-1,-1), 12),
        ("RIGHTPADDING", (0,0), (-1,-1), 12),
        ("TOPPADDING", (0,0), (-1,-1), 10),
        ("BOTTOMPADDING", (0,0), (-1,-1), 10),
    ]))
    return outer


def kpi_row(items, col_width=1.7*inch):
    cells = [kpi_card(v, l, c, col_width) for v, l, c in items]
    return Table([cells], colWidths=[col_width]*len(cells), hAlign="LEFT")


def bordered_table(data, col_widths=None, header_bg=NAVY, alt_bg=LIGHTBG,
                   first_col_bold=False, font_size=9.5):
    if col_widths is None:
        col_widths = [1.0*inch]*len(data[0])
    t = Table(data, colWidths=col_widths, hAlign="LEFT")
    style = [
        ("BACKGROUND", (0,0), (-1,0), header_bg),
        ("TEXTCOLOR",  (0,0), (-1,0), white),
        ("FONTNAME",   (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE",   (0,0), (-1,0), font_size),
        ("FONTSIZE",   (0,1), (-1,-1), font_size),
        ("FONTNAME",   (0,1), (-1,-1), "Helvetica"),
        ("ALIGN",      (0,0), (-1,0), "LEFT"),
        ("VALIGN",     (0,0), (-1,-1), "MIDDLE"),
        ("LEFTPADDING", (0,0), (-1,-1), 7),
        ("RIGHTPADDING", (0,0), (-1,-1), 7),
        ("TOPPADDING", (0,0), (-1,-1), 5),
        ("BOTTOMPADDING", (0,0), (-1,-1), 5),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [white, alt_bg]),
        ("LINEBELOW", (0,1), (-1,-2), 0.25, LIGHTGRAY),
        ("BOX", (0,0), (-1,-1), 0.5, LIGHTGRAY),
    ]
    if first_col_bold:
        style.append(("FONTNAME", (0,1), (0,-1), "Helvetica-Bold"))
        style.append(("TEXTCOLOR", (0,1), (0,-1), SLATE))
    t.setStyle(TableStyle(style))
    return t


def fmt_int(v):
    if v is None or v == '': return '—'
    try: return f'{int(float(v)):,}'
    except: return str(v)


def fmt_dollar(v):
    if v is None or v == '': return '—'
    try: return f'${int(float(v)):,}'
    except: return str(v)


def fmt_status_phase(lead):
    """Compact phase tag: e.g. 'LM Cold', 'Acq MO'."""
    boards = lead.get('boards', [])
    status = lead.get('status') or '—'
    # Map common statuses
    short_status = {
        'Cold Lead': 'Cold', 'Warm Lead': 'Warm', 'Hot Lead': 'Hot',
        'No Contact New Lead': 'No Contact', 'new_lead': 'New',
        'Ghosting Lead': 'Ghosting', 'MAKE OFFER': 'MAKE OFFER',
    }.get(status, status)
    where = '/'.join(boards) if boards else '—'
    return f'{where}  {short_status}'


# ── Page templates ───────────────────────────────────────────────────────────

def on_first_page(canvas, doc):
    canvas.setFillColor(NAVY)
    canvas.rect(0, LETTER[1] - 3.6*inch, LETTER[0], 3.6*inch, fill=1, stroke=0)
    canvas.setFillColor(ORANGE)
    canvas.rect(0, LETTER[1] - 3.7*inch, LETTER[0], 0.1*inch, fill=1, stroke=0)


def on_later_pages(canvas, doc):
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, LETTER[0], 0.45*inch, fill=1, stroke=0)
    canvas.setFillColor(white)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(0.6*inch, 0.18*inch, "Florida Cash Real Estate  |  Lead-to-Market Alignment Report  |  April 28, 2026")
    canvas.drawRightString(LETTER[0] - 0.6*inch, 0.18*inch, f"Page {doc.page}")
    canvas.setFillColor(ORANGE)
    canvas.rect(0, LETTER[1] - 0.08*inch, LETTER[0], 0.08*inch, fill=1, stroke=0)


# ── Main builder ──────────────────────────────────────────────────────────────

def build():
    market = json.loads(Path("/tmp/market_top_data_full.json").read_text())
    leads = json.loads(Path("/tmp/lead_market_alignment.json").read_text())

    # Compute aggregates
    counties_to_show = ['Duval','Pinellas','Hillsborough','Orange','Pasco','Escambia']
    total_leads = sum(leads.get(c,{}).get('total_leads',0) for c in counties_to_show)
    in_top3_zip = 0
    in_top10_nbhd = 0
    for c in counties_to_show:
        if c not in market: continue
        top3 = [z['zip'] for z in market[c]['zips'][:3]]
        top10n = [n['neighborhood'] for n in market[c]['neighborhoods']]
        ld = leads.get(c,{})
        for z in top3:
            in_top3_zip += len(ld.get('leads_by_zip',{}).get(z,[]))
        for n in top10n:
            in_top10_nbhd += len(ld.get('leads_by_nbhd',{}).get(n,[]))

    pct_zip = in_top3_zip / total_leads * 100 if total_leads else 0
    pct_nbhd = in_top10_nbhd / total_leads * 100 if total_leads else 0

    # Build doc
    doc = SimpleDocTemplate(
        str(OUT), pagesize=LETTER,
        leftMargin=0.6*inch, rightMargin=0.6*inch,
        topMargin=0.6*inch,  bottomMargin=0.7*inch,
        title="Lead-to-Market Alignment — FCRE",
        author="FCRE QA Agent",
    )
    s = []

    # ──────────────────────── COVER ────────────────────────
    s.append(Spacer(1, 0.5*inch))
    s.append(Paragraph('<font color="#e67e22"><b>FOCUS REPORT</b></font>', S_KICKER))
    s.append(Spacer(1, 0.1*inch))
    s.append(Paragraph("Lead-to-Market<br/>Alignment", S_TITLE))
    s.append(Spacer(1, 0.05*inch))
    s.append(Paragraph(f"Florida Cash Real Estate  ·  April 28, 2026", S_SUBTITLE))
    s.append(Spacer(1, 1.1*inch))

    s.append(Paragraph('<font color="#e67e22"><b>THE HIGH-LEVERAGE SUBSET</b></font>', S_KICKER))
    s.append(Spacer(1, 6))
    s.append(kpi_row([
        (str(total_leads),                   "Total Active Leads",   NAVY),
        (str(in_top3_zip),                   "In Top 3 ZIPs",        ORANGE),
        (f"{pct_zip:.1f}%",                  "of Pipeline",          GRAY),
        (str(in_top10_nbhd),                 "In Top 10 Nbhds",      RED),
    ], col_width=1.7*inch))
    s.append(Spacer(1, 0.4*inch))

    s.append(Paragraph(
        "Of the records on our Lead Management and Acquisitions boards, a small subset sits in the "
        "highest-converting ZIPs and neighborhoods identified by the FCRE market analysis. These are "
        "the leads where focused effort produces the best return — where the local investor activity, "
        "median values, and sale velocity align with our wholesale buy-box. This report identifies "
        "exactly which leads they are, county by county, so the team can dial in.",
        S_LEAD))

    s.append(PageBreak())

    # ──────────────────────── EXEC SUMMARY ────────────────────────
    s.append(section_header("Executive Summary"))
    s.append(Spacer(1, 12))
    s.append(Paragraph(
        "The market analysis ranks ZIPs and neighborhoods in each FCRE county by investor transaction "
        "volume, sale velocity, and median value. Top 3 ZIPs are the highest-priority outreach zones; "
        "top 10 neighborhoods are the hyper-focused subset within those zones.",
        S_BODY))

    s.append(Paragraph("Pipeline alignment by county", S_H2))
    summary = [["County","Total Leads","In Top 3 ZIP","%","In Top 10 Nbhd","%"]]
    for c in counties_to_show:
        if c not in market or c not in leads: continue
        ld = leads[c]
        total = ld.get('total_leads',0)
        if total == 0: continue
        top3 = [z['zip'] for z in market[c]['zips'][:3]]
        top10n = [n['neighborhood'] for n in market[c]['neighborhoods']]
        in_z = sum(len(ld.get('leads_by_zip',{}).get(z,[])) for z in top3)
        in_n = sum(len(ld.get('leads_by_nbhd',{}).get(n,[])) for n in top10n)
        summary.append([c, str(total), str(in_z), f'{in_z/total*100:.1f}%', str(in_n), f'{in_n/total*100:.1f}%'])
    summary.append(["TOTAL", str(total_leads), str(in_top3_zip), f'{pct_zip:.1f}%', str(in_top10_nbhd), f'{pct_nbhd:.1f}%'])
    s.append(bordered_table(summary,
                            col_widths=[1.5*inch, 1.0*inch, 1.0*inch, 0.7*inch, 1.2*inch, 0.7*inch],
                            first_col_bold=True))
    s.append(Spacer(1, 12))

    s.append(Paragraph("How to read this report", S_H2))
    s.append(Paragraph(
        "Each county page lists the top 3 ZIPs (with investor activity stats) and top 10 neighborhoods "
        "(with parent ZIP and investor activity), shows our lead count in each priority zone, and lists "
        "the specific lead addresses sitting in top neighborhoods. Those addresses are the highest-leverage "
        "subset of the pipeline — the ones to call first, mail first, and underwrite first.",
        S_BODY))

    s.append(Paragraph("What \"investor transactions\" means", S_H2))
    s.append(Paragraph(
        "<b>Inv Trans 6mo</b> = number of off-market investor purchases recorded in that ZIP or neighborhood "
        "in the trailing six months. High numbers signal an active wholesale market — meaning sellers are "
        "willing to do off-market deals and exit buyers are ready to deploy capital. The Hot threshold for "
        "our routing rule (AI ≥ 90 + real distressor + equity ≥ 50%) layers on top of these zones to identify "
        "the highest-conviction deals.",
        S_BODY))

    s.append(PageBreak())

    # ──────────────────────── PER-COUNTY PAGES ────────────────────────
    for county in counties_to_show:
        if county not in market or county not in leads: continue
        ld = leads[county]
        total = ld.get('total_leads',0)
        if total == 0: continue

        zips = market[county]['zips']
        nbhds = market[county]['neighborhoods']
        top3z = [z['zip'] for z in zips[:3]]
        top10n_names = [n['neighborhood'] for n in nbhds]

        in_z = sum(len(ld.get('leads_by_zip',{}).get(z,[])) for z in top3z)
        in_n = sum(len(ld.get('leads_by_nbhd',{}).get(n,[])) for n in top10n_names)

        s.append(section_header(f"{county} County"))
        s.append(Spacer(1, 10))

        s.append(kpi_row([
            (str(total),         "Total Leads",       NAVY),
            (str(in_z),          "In Top 3 ZIPs",     ORANGE),
            (f"{(in_z/total*100):.1f}%", "of County",  GRAY),
            (str(in_n),          "In Top 10 Nbhds",   RED),
        ], col_width=1.7*inch))
        s.append(Spacer(1, 14))

        # Top 3 ZIPs table
        s.append(Paragraph(f"Top 3 ZIPs in {county}", S_H2))
        zip_data = [["Rank","ZIP","Our Leads","Inv Trans 6mo","Homes on Mkt","Median Value","Median DOM"]]
        for z in zips[:3]:
            our = len(ld.get('leads_by_zip',{}).get(z['zip'],[]))
            zip_data.append([
                str(z['rank']), z['zip'], str(our),
                fmt_int(z.get('inv_trans_6mo')),
                fmt_int(z.get('homes_on_market')),
                fmt_dollar(z.get('median_value')),
                fmt_int(z.get('median_dom')),
            ])
        s.append(bordered_table(zip_data,
                                col_widths=[0.55*inch,0.7*inch,0.85*inch,1.15*inch,1.1*inch,1.25*inch,0.95*inch],
                                font_size=9))
        s.append(Spacer(1, 14))

        # Top 10 neighborhoods table
        s.append(Paragraph(f"Top 10 Neighborhoods in {county}", S_H2))
        nb_data = [["#","Neighborhood","Parent ZIP","Our Leads","Inv Trans 6mo","Median Value"]]
        for n in nbhds:
            our = len(ld.get('leads_by_nbhd',{}).get(n['neighborhood'],[]))
            mark = '★' if our > 0 else ''
            nb_data.append([
                str(n['rank']),
                f"{mark} {n['neighborhood']}".strip(),
                str(n['parent_zip'] or '—'),
                str(our),
                fmt_int(n.get('inv_trans_6mo')),
                fmt_dollar(n.get('median_value')),
            ])
        s.append(bordered_table(nb_data,
                                col_widths=[0.4*inch,2.4*inch,1.0*inch,0.85*inch,1.1*inch,1.2*inch],
                                font_size=9))
        s.append(Spacer(1, 14))

        # Lead lists in priority zones
        # Show specific leads in top neighborhoods (the highest-leverage)
        if in_n > 0:
            s.append(Paragraph(f"Leads in {county} top-10 neighborhoods — focus list", S_H2))
            lead_rows = [["Address","Neighborhood","Status","Where"]]
            for n_name in top10n_names:
                for lead in ld.get('leads_by_nbhd',{}).get(n_name,[]):
                    lead_rows.append([
                        lead['street'][:30],
                        n_name[:24],
                        lead['status'][:14] if lead['status'] else '—',
                        '/'.join(lead['boards']),
                    ])
            s.append(bordered_table(lead_rows,
                                    col_widths=[2.3*inch,2.0*inch,1.5*inch,0.9*inch],
                                    font_size=8.5, header_bg=ORANGE))
        else:
            s.append(Paragraph(
                f"<i>No current leads sit in the top 10 neighborhoods for {county}. "
                "Marketing in this county should consider whether the priority neighborhoods are "
                "being sourced.</i>", S_BODY))

        s.append(PageBreak())

    # ──────────────────────── ACTION PAGE ────────────────────────
    s.append(section_header("How to Use This Report", color=ORANGE))
    s.append(Spacer(1, 12))

    s.append(Paragraph("Three action paths from this analysis", S_H2))
    s.append(Paragraph(
        f"<b>1. Dial in on the {in_top10_nbhd}-record focus list.</b> Across the active counties, "
        f"{in_top10_nbhd} of our {total_leads} active leads sit in a top-10 neighborhood. These are "
        "the highest-leverage records in the whole pipeline — the addresses where local investor "
        "activity is highest and our market analysis says the deals are most actionable. Quinton, Tim, "
        "and Jay should treat these as the priority queue for next-call, next-mailer, and next-offer.",
        S_BODY))
    s.append(Paragraph(
        f"<b>2. Audit marketing focus in low-aligned counties.</b> Orange shows the lowest top-3-ZIP "
        f"alignment. Investigate whether the marketing team is sourcing data from outside the priority "
        f"ZIPs identified in the market analysis, and re-aim if needed.",
        S_BODY))
    s.append(Paragraph(
        f"<b>3. Combine with the AI-score routing rule.</b> The Layer 2 temperature audit (parked work) "
        f"will use the same AI score + distressor + equity rule we applied to LM Needs Review and Acq "
        f"Offer Follow-Up. Records in priority neighborhoods AND meeting the Hot bar (AI ≥ 90 + real "
        f"distressor + equity ≥ 50%) are the absolute top of the pile.",
        S_BODY))

    s.append(Spacer(1, 14))
    s.append(Paragraph("Methodology notes", S_H2))
    s.append(Paragraph(
        "• <b>ZIP matching</b> is exact (5-digit). Reliable.<br/>"
        "• <b>Neighborhood matching</b> is fuzzy (case-insensitive + name-prefix). Some leads with "
        "valid neighborhoods may be missed if the CRM name and the market analysis name diverge. The "
        "neighborhood field on the CRM record is set by SiftMap; the market analysis names sometimes "
        "include county or city qualifiers.<br/>"
        "• <b>Lead totals</b> reflect unique records on either the LM or Acquisitions boards as of "
        "April 28, 2026, after the QA hygiene cleanup.<br/>"
        "• <b>Source files</b>: market analysis at "
        "<font color='#7f8c8d'>Marketing/Market Analysis/2026-04-24 FL County Research (SFR+MH+TH)/*_v3.xlsx</font>; "
        "lead data pulled live from DataSift.",
        S_BODY))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.build(s, onFirstPage=on_first_page, onLaterPages=on_later_pages)
    print(f"PDF written: {OUT}")
    print(f"Size: {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    build()
