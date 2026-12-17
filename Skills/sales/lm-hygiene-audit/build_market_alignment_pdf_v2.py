#!/usr/bin/env python3
"""
build_market_alignment_pdf_v2.py — expanded Lead-to-Market Alignment Report.

Adds vs v1:
  • Top 5 ZIPs (up from 3) and top 20 neighborhoods (up from 10) per county
  • Off-market investor AI score overlay throughout
  • Per-county AI score distribution
  • AI score on every focus-list lead
  • Headline overlap callout: leads in top 20 nbhd AND scoring 90+

Inputs:
  /tmp/market_top_data_full.json     (top ZIPs + neighborhoods per county)
  /tmp/all_leads_with_ai.json        (every lead with AI scores + equity)
  /tmp/lead_market_alignment_v2.json (per-county aggregations)

Output:
  Administrative/QA/Resources/audits/Lead-Market-Alignment-Report-v2-2026-04-28.pdf
"""
from __future__ import annotations
import json
from collections import Counter
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle,
)

# FCRE brand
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
OUT = FCRE_ROOT / "Administrative/QA/Resources/audits/Lead-Market-Alignment-Report-v2-2026-04-28.pdf"

sample = getSampleStyleSheet()
S_TITLE     = ParagraphStyle("title",     parent=sample["Title"],     fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=white,  alignment=TA_LEFT, spaceAfter=8)
S_SUBTITLE  = ParagraphStyle("subtitle",  parent=sample["Normal"],    fontName="Helvetica",      fontSize=13, leading=17, textColor=HexColor("#a0aec0"), alignment=TA_LEFT, spaceAfter=4)
S_H1        = ParagraphStyle("h1",        parent=sample["Heading1"],  fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=NAVY,    spaceBefore=14, spaceAfter=10)
S_H2        = ParagraphStyle("h2",        parent=sample["Heading2"],  fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=SLATE,   spaceBefore=10, spaceAfter=6)
S_H3        = ParagraphStyle("h3",        parent=sample["Heading3"],  fontName="Helvetica-Bold", fontSize=11, leading=15, textColor=SLATE,   spaceBefore=8,  spaceAfter=4)
S_BODY      = ParagraphStyle("body",      parent=sample["Normal"],    fontName="Helvetica",      fontSize=10.5, leading=15, textColor=TEXT,  spaceAfter=6)
S_LEAD      = ParagraphStyle("lead",      parent=S_BODY,              fontSize=11.5, leading=17,  textColor=SLATE)
S_KICKER    = ParagraphStyle("kicker",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=9, leading=11,  textColor=ORANGE, spaceAfter=2, alignment=TA_LEFT)
S_SECTION_W = ParagraphStyle("secw",      parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=white,  alignment=TA_LEFT)
S_KPI_NUM   = ParagraphStyle("kpinum",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=NAVY,   alignment=TA_LEFT)
S_KPI_LBL   = ParagraphStyle("kpilbl",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=8, leading=10,  textColor=GRAY,   alignment=TA_LEFT)


def section_header(text, color=NAVY):
    t = Table([[Paragraph(f'<font color="white"><b>{text}</b></font>', S_SECTION_W)]], colWidths=[7.0*inch])
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),color),("LEFTPADDING",(0,0),(-1,-1),14),
        ("RIGHTPADDING",(0,0),(-1,-1),14),("TOPPADDING",(0,0),(-1,-1),9),("BOTTOMPADDING",(0,0),(-1,-1),9)]))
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
        ("BACKGROUND",(0,0),(-1,-1),white),("BOX",(0,0),(-1,-1),0.6,LIGHTGRAY),
        ("LEFTPADDING",(0,0),(-1,-1),12),("RIGHTPADDING",(0,0),(-1,-1),12),
        ("TOPPADDING",(0,0),(-1,-1),10),("BOTTOMPADDING",(0,0),(-1,-1),10)]))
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
        ("BACKGROUND",(0,0),(-1,0),header_bg),("TEXTCOLOR",(0,0),(-1,0),white),
        ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
        ("FONTSIZE",(0,0),(-1,0),font_size),("FONTSIZE",(0,1),(-1,-1),font_size),
        ("FONTNAME",(0,1),(-1,-1),"Helvetica"),("ALIGN",(0,0),(-1,0),"LEFT"),
        ("VALIGN",(0,0),(-1,-1),"MIDDLE"),
        ("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),
        ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[white,alt_bg]),
        ("LINEBELOW",(0,1),(-1,-2),0.25,LIGHTGRAY),
        ("BOX",(0,0),(-1,-1),0.5,LIGHTGRAY),
    ]
    if first_col_bold:
        style.append(("FONTNAME",(0,1),(0,-1),"Helvetica-Bold"))
        style.append(("TEXTCOLOR",(0,1),(0,-1),SLATE))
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


def fmt_score(v):
    if v is None: return '—'
    try: return str(int(v))
    except: return str(v)


def ai_bucket(s):
    if s is None: return 'no-score'
    try: n = int(s)
    except: return 'no-score'
    if n >= 90: return '90+'
    if n >= 80: return '80-89'
    if n >= 60: return '60-79'
    if n >= 40: return '40-59'
    if n >= 20: return '20-39'
    return '0-19'


def avg_score(leads):
    """Average AI score across a list of leads (skip None)."""
    scores = [l.get('investor_off_market_score') for l in leads if l.get('investor_off_market_score') is not None]
    if not scores: return None
    try:
        nums = [int(s) for s in scores]
        return round(sum(nums)/len(nums), 1)
    except:
        return None


def on_first_page(canvas, doc):
    canvas.setFillColor(NAVY); canvas.rect(0, LETTER[1]-3.6*inch, LETTER[0], 3.6*inch, fill=1, stroke=0)
    canvas.setFillColor(ORANGE); canvas.rect(0, LETTER[1]-3.7*inch, LETTER[0], 0.1*inch, fill=1, stroke=0)


def on_later_pages(canvas, doc):
    canvas.setFillColor(NAVY); canvas.rect(0, 0, LETTER[0], 0.45*inch, fill=1, stroke=0)
    canvas.setFillColor(white); canvas.setFont("Helvetica", 8)
    canvas.drawString(0.6*inch, 0.18*inch, "Florida Cash Real Estate  |  Lead-to-Market Alignment v2  |  April 28, 2026")
    canvas.drawRightString(LETTER[0]-0.6*inch, 0.18*inch, f"Page {doc.page}")
    canvas.setFillColor(ORANGE); canvas.rect(0, LETTER[1]-0.08*inch, LETTER[0], 0.08*inch, fill=1, stroke=0)


def build():
    market = json.loads(Path("/tmp/market_top_data_full.json").read_text())
    leads = json.loads(Path("/tmp/lead_market_alignment_v2.json").read_text())

    counties = ['Duval','Pinellas','Hillsborough','Orange','Pasco','Escambia']

    # Aggregates
    total_leads = sum(leads.get(c,{}).get('total',0) for c in counties)
    in_top5_zip_total = 0
    in_top20_nbhd_total = 0
    overlap_top20_and_90 = 0
    all_county_scores = Counter()

    for c in counties:
        if c not in market or c not in leads: continue
        top5 = [z['zip'] for z in market[c]['zips'][:5]]
        top20 = [n['neighborhood'] for n in market[c]['neighborhoods']]
        ld = leads[c]
        for z in top5:
            in_top5_zip_total += len(ld.get('leads_by_zip',{}).get(z,[]))
        for n in top20:
            for lead in ld.get('leads_by_nbhd',{}).get(n,[]):
                in_top20_nbhd_total += 1
                if ai_bucket(lead.get('investor_off_market_score')) == '90+':
                    overlap_top20_and_90 += 1
        for lead in ld.get('all_leads_in_county',[]):
            all_county_scores[ai_bucket(lead.get('investor_off_market_score'))] += 1

    score_90_plus = all_county_scores.get('90+', 0)
    score_80_plus = all_county_scores.get('90+', 0) + all_county_scores.get('80-89', 0)

    doc = SimpleDocTemplate(
        str(OUT), pagesize=LETTER,
        leftMargin=0.6*inch, rightMargin=0.6*inch,
        topMargin=0.6*inch,  bottomMargin=0.7*inch,
        title="Lead-to-Market Alignment v2 — FCRE",
        author="FCRE QA Agent",
    )
    s = []

    # ──────────────────────── COVER ────────────────────────
    s.append(Spacer(1, 0.5*inch))
    s.append(Paragraph('<font color="#e67e22"><b>FOCUS REPORT — v2</b></font>', S_KICKER))
    s.append(Spacer(1, 0.1*inch))
    s.append(Paragraph("Lead-to-Market<br/>Alignment + AI Score", S_TITLE))
    s.append(Spacer(1, 0.05*inch))
    s.append(Paragraph(f"Florida Cash Real Estate  ·  April 28, 2026", S_SUBTITLE))
    s.append(Spacer(1, 0.9*inch))

    s.append(Paragraph('<font color="#e67e22"><b>THE TOP-OF-THE-PILE</b></font>', S_KICKER))
    s.append(Spacer(1, 6))
    s.append(kpi_row([
        (str(total_leads),                      "Active Leads",       NAVY),
        (str(in_top5_zip_total),                "Top 5 ZIPs",         ORANGE),
        (str(in_top20_nbhd_total),              "Top 20 Nbhds",       RED),
        (str(overlap_top20_and_90),             "Top Nbhd + AI 90+",  GREEN),
    ], col_width=1.7*inch))
    s.append(Spacer(1, 0.4*inch))

    s.append(Paragraph(
        f"This report cross-references our pipeline against the FCRE market analysis and overlays the "
        f"<b>off-market investor AI score</b> directly from SiftMap. The headline: <b>{overlap_top20_and_90} "
        f"records</b> sit in a top-20 neighborhood AND score 90+ on the AI model — that's the absolute "
        f"highest-leverage subset of the {total_leads}-record pipeline. These are the deals where local "
        f"investor activity, our market analysis, and the AI's investor-fit signal all agree.",
        S_LEAD))

    s.append(PageBreak())

    # ──────────────────────── EXEC SUMMARY ────────────────────────
    s.append(section_header("Executive Summary"))
    s.append(Spacer(1, 12))

    s.append(Paragraph("Pipeline alignment by county", S_H2))
    summary = [["County","Total","Top 5 ZIPs","%","Top 20 Nbhds","%","Avg AI"]]
    for c in counties:
        if c not in market or c not in leads: continue
        ld = leads[c]
        total = ld.get('total',0)
        if total == 0: continue
        top5 = [z['zip'] for z in market[c]['zips'][:5]]
        top20 = [n['neighborhood'] for n in market[c]['neighborhoods']]
        in_z = sum(len(ld.get('leads_by_zip',{}).get(z,[])) for z in top5)
        in_n = sum(len(ld.get('leads_by_nbhd',{}).get(n,[])) for n in top20)
        avg = avg_score(ld.get('all_leads_in_county',[]))
        summary.append([
            c, str(total), str(in_z), f'{in_z/total*100:.1f}%',
            str(in_n), f'{in_n/total*100:.1f}%',
            f'{avg:.0f}' if avg else '—',
        ])
    avg_overall = avg_score([l for c in counties for l in leads.get(c,{}).get('all_leads_in_county',[])])
    summary.append(["TOTAL", str(total_leads), str(in_top5_zip_total),
                    f'{in_top5_zip_total/total_leads*100:.1f}%',
                    str(in_top20_nbhd_total), f'{in_top20_nbhd_total/total_leads*100:.1f}%',
                    f'{avg_overall:.0f}' if avg_overall else '—'])
    s.append(bordered_table(summary,
                            col_widths=[1.5*inch,0.7*inch,0.95*inch,0.65*inch,1.1*inch,0.65*inch,0.85*inch],
                            first_col_bold=True))
    s.append(Spacer(1, 14))

    s.append(Paragraph("AI score distribution — full pipeline", S_H2))
    s.append(Paragraph(
        f"Off-market investor AI score (SiftMap, 0–100). Higher = better off-market deal fit. "
        f"<b>{score_90_plus} records</b> ({score_90_plus/total_leads*100:.1f}%) score 90 or above; "
        f"<b>{score_80_plus} records</b> ({score_80_plus/total_leads*100:.1f}%) score 80 or above.",
        S_BODY))

    score_data = [["AI Score Bucket","Records","% of Pipeline"]]
    for b in ['90+','80-89','60-79','40-59','20-39','0-19','no-score']:
        n = all_county_scores.get(b, 0)
        if n == 0: continue
        score_data.append([b, str(n), f'{n/total_leads*100:.1f}%'])
    s.append(bordered_table(score_data, col_widths=[1.7*inch, 1.3*inch, 1.5*inch],
                            font_size=9.5, first_col_bold=True))

    s.append(PageBreak())

    # ──────────────────────── PER-COUNTY PAGES ────────────────────────
    for county in counties:
        if county not in market or county not in leads: continue
        ld = leads[county]
        total = ld.get('total',0)
        if total == 0: continue

        zips = market[county]['zips']
        nbhds = market[county]['neighborhoods']
        top5z_set = set(z['zip'] for z in zips[:5])
        top20n_names = [n['neighborhood'] for n in nbhds]

        in_z = sum(len(ld.get('leads_by_zip',{}).get(z,[])) for z in top5z_set)
        in_n_leads = []
        for n_name in top20n_names:
            in_n_leads.extend(ld.get('leads_by_nbhd',{}).get(n_name, []))
        in_n = len(in_n_leads)

        avg_ai_county = avg_score(ld.get('all_leads_in_county',[]))
        score_dist = Counter()
        for lead in ld.get('all_leads_in_county',[]):
            score_dist[ai_bucket(lead.get('investor_off_market_score'))] += 1
        county_90plus = score_dist.get('90+', 0)

        s.append(section_header(f"{county} County"))
        s.append(Spacer(1, 10))
        s.append(kpi_row([
            (str(total),                 "Total Leads",      NAVY),
            (str(in_z),                  "Top 5 ZIPs",       ORANGE),
            (str(in_n),                  "Top 20 Nbhds",     RED),
            (str(county_90plus),         "AI 90+",           GREEN),
        ], col_width=1.7*inch))
        s.append(Spacer(1, 14))

        # Top 5 ZIPs
        s.append(Paragraph(f"Top 5 ZIPs in {county}", S_H2))
        zip_data = [["#","ZIP","Our","Avg AI","Inv Trans 6mo","Homes Mkt","Median Value","DOM"]]
        for z in zips[:5]:
            our_leads = ld.get('leads_by_zip',{}).get(z['zip'], [])
            our = len(our_leads)
            avg = avg_score(our_leads)
            zip_data.append([
                str(z['rank']), z['zip'], str(our),
                f'{avg:.0f}' if avg else '—',
                fmt_int(z.get('inv_trans_6mo')), fmt_int(z.get('homes_on_market')),
                fmt_dollar(z.get('median_value')), fmt_int(z.get('median_dom')),
            ])
        s.append(bordered_table(zip_data,
                                col_widths=[0.4*inch,0.65*inch,0.55*inch,0.7*inch,1.1*inch,0.95*inch,1.2*inch,0.65*inch],
                                font_size=8.5))
        s.append(Spacer(1, 12))

        # Top 20 neighborhoods
        s.append(Paragraph(f"Top 20 Neighborhoods in {county}", S_H2))
        nb_data = [["#","Neighborhood","Parent ZIP","Our","Avg AI","Inv Trans 6mo","Median Value"]]
        for n in nbhds:
            our_leads = ld.get('leads_by_nbhd',{}).get(n['neighborhood'], [])
            our = len(our_leads)
            mark = '★' if our > 0 else ''
            avg = avg_score(our_leads)
            nb_data.append([
                str(n['rank']),
                f"{mark} {n['neighborhood']}".strip(),
                str(n['parent_zip'] or '—'),
                str(our),
                f'{avg:.0f}' if avg else '—',
                fmt_int(n.get('inv_trans_6mo')),
                fmt_dollar(n.get('median_value')),
            ])
        s.append(bordered_table(nb_data,
                                col_widths=[0.35*inch,2.4*inch,0.85*inch,0.5*inch,0.65*inch,1.0*inch,1.2*inch],
                                font_size=8))
        s.append(PageBreak())

        # AI score distribution for the county
        s.append(Paragraph(f"{county} County — AI score distribution", S_H2))
        score_rows = [["AI Bucket","Total in County","In Top 5 ZIPs","In Top 20 Nbhds","Top Nbhd + Bucket"]]
        # Need: per bucket — count in county, in top5 zip, in top20 nbhd, in top20 + this bucket
        zips_top5_lookup = top5z_set
        nbhds_top20_lookup = set(top20n_names)
        for b in ['90+','80-89','60-79','40-59','20-39','0-19','no-score']:
            in_county = score_dist.get(b, 0)
            if in_county == 0: continue
            in_top5_b = sum(1 for lead in ld.get('all_leads_in_county',[])
                            if ai_bucket(lead.get('investor_off_market_score')) == b
                            and lead.get('zip') in zips_top5_lookup)
            in_top20_b = sum(1 for lead in in_n_leads
                             if ai_bucket(lead.get('investor_off_market_score')) == b)
            score_rows.append([b, str(in_county), str(in_top5_b), str(in_top20_b), f'{in_top20_b}'])
        s.append(bordered_table(score_rows,
                                col_widths=[1.0*inch,1.3*inch,1.2*inch,1.4*inch,1.5*inch],
                                font_size=9, first_col_bold=True))
        s.append(Spacer(1, 14))

        # Focus list — leads in top neighborhoods, sorted by AI score desc
        if in_n_leads:
            in_n_leads_sorted = sorted(
                in_n_leads,
                key=lambda l: (l.get('investor_off_market_score') or -1),
                reverse=True,
            )
            s.append(Paragraph(f"Focus list — leads in {county} top-20 neighborhoods, sorted by AI score", S_H2))
            focus_rows = [["AI", "Address", "Neighborhood", "Status", "Where"]]
            for lead in in_n_leads_sorted:
                # Find which top neighborhood this lead matched
                matched_nbhd = '—'
                for top_n in top20n_names:
                    if lead in ld.get('leads_by_nbhd',{}).get(top_n,[]):
                        matched_nbhd = top_n
                        break
                focus_rows.append([
                    fmt_score(lead.get('investor_off_market_score')),
                    (lead.get('street') or '?')[:30],
                    matched_nbhd[:24],
                    (lead.get('status') or '—')[:14],
                    '/'.join(lead.get('boards',[])),
                ])
            s.append(bordered_table(focus_rows,
                                    col_widths=[0.5*inch, 2.2*inch, 2.0*inch, 1.2*inch, 0.8*inch],
                                    font_size=8, header_bg=ORANGE))
        else:
            s.append(Paragraph(
                f"<i>No current leads sit in the top 20 neighborhoods for {county}. Marketing in this "
                f"county should consider whether the priority neighborhoods are being sourced.</i>", S_BODY))

        s.append(PageBreak())

    # ──────────────────────── ACTION PAGE ────────────────────────
    s.append(section_header("How to Use This Report", color=ORANGE))
    s.append(Spacer(1, 12))

    s.append(Paragraph("The three priority tiers", S_H2))
    tier_data = [
        ["Tier","Criteria","Records","What it means"],
        ["★★★", "Top 20 nbhd  AND  AI 90+",
         str(overlap_top20_and_90),
         "Highest-conviction. Local investor activity + market analysis + AI all align."],
        ["★★", "Top 20 nbhd (any AI score)",
         str(in_top20_nbhd_total),
         "Strong neighborhood signal. The hyper-focused subset within priority ZIPs."],
        ["★",  "Top 5 ZIP (any AI score)",
         str(in_top5_zip_total),
         "Priority outreach zone. Focus mailers / dial sessions here first."],
        ["—",  "AI 90+ overall",
         str(score_90_plus),
         "Quality signal regardless of geography. Cross-reference with distressors."],
    ]
    s.append(bordered_table(tier_data,
                            col_widths=[0.6*inch,2.2*inch,0.8*inch,3.4*inch],
                            font_size=9, first_col_bold=True))
    s.append(Spacer(1, 14))

    s.append(Paragraph("Three action paths", S_H2))
    s.append(Paragraph(
        f"<b>1. The {overlap_top20_and_90}-record top-of-pile.</b> Treat these as the absolute priority queue. "
        f"Look at the focus list on each county page (sorted by AI score) and lock onto the top scorers first. "
        f"Quinton, Tim, and Jay should each have these in front of them as the highest-priority records.",
        S_BODY))
    s.append(Paragraph(
        f"<b>2. Audit marketing in low-aligned counties.</b> Orange's top-5-ZIP alignment is only "
        f"{leads.get('Orange',{}).get('total',0) and round(sum(len(leads['Orange'].get('leads_by_zip',{}).get(z,[])) for z in [zz['zip'] for zz in market['Orange']['zips'][:5]])/leads['Orange']['total']*100,1) or 0}%. "
        f"Pinellas is {leads.get('Pinellas',{}).get('total',0) and round(sum(len(leads['Pinellas'].get('leads_by_zip',{}).get(z,[])) for z in [zz['zip'] for zz in market['Pinellas']['zips'][:5]])/leads['Pinellas']['total']*100,1) or 0}%. "
        f"Investigate sourcing in those counties to push more lead volume into the priority ZIPs.",
        S_BODY))
    s.append(Paragraph(
        f"<b>3. Use the AI score distribution to set a Layer 2 demotion bar.</b> {score_90_plus} records "
        f"score 90+; only {all_county_scores.get('20-39',0) + all_county_scores.get('0-19',0)} score below 40. "
        f"Records sitting Cold/Warm/Hot for a long time with sub-40 AI scores are candidates for ghosting "
        f"or terminal moves in the upcoming Layer 2 temperature audit.",
        S_BODY))

    s.append(Spacer(1, 14))
    s.append(Paragraph("Methodology notes", S_H2))
    s.append(Paragraph(
        "• <b>Top 5 ZIPs</b> ranked by ZIP score (composite of investor transactions, sale velocity, median value).<br/>"
        "• <b>Top 20 neighborhoods</b> ranked by investor transactions in 6 months (primary signal).<br/>"
        "• <b>AI score</b> = SiftMap's <i>off-market investor AI score</i> (0–100). Pulled fresh via SiftMap "
        "search_by_ids batch call for all records with a stamped dataflik_id (1,040 of 1,053).<br/>"
        "• <b>Avg AI</b> column is the mean off-market AI score across our leads in that zone.<br/>"
        "• <b>Focus list</b> per county is sorted by AI score descending — call from the top.<br/>"
        "• <b>Lead totals</b>: unique records on either LM or Acquisitions board as of April 28, 2026, post-cleanup.<br/>"
        "• <b>Source files</b>: market analysis at "
        "<font color='#7f8c8d'>Marketing/Market Analysis/2026-04-24 FL County Research (SFR+MH+TH)/*_v3.xlsx</font>.",
        S_BODY))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.build(s, onFirstPage=on_first_page, onLaterPages=on_later_pages)
    print(f"PDF written: {OUT}")
    print(f"Size: {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    build()
