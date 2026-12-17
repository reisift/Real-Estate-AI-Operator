#!/usr/bin/env python3
"""
build_report_pdf.py — produce the LM Hygiene Cleanup Report as a branded PDF.

FCRE brand palette (from existing underwriting reports):
  Primary navy:    #1a2332
  Slate secondary: #2c3e50
  Accent orange:   #e67e22
  Success green:   #27ae60
  Alert red:       #e74c3c
  Warning yellow:  #f39c12
  Light bg:        #f0f2f5
  Mid gray:        #7f8c8d
"""
from __future__ import annotations
from datetime import date
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak,
    Table, TableStyle, KeepTogether
)

# ── Brand palette ─────────────────────────────────────────────────────────────
NAVY   = HexColor("#1a2332")
SLATE  = HexColor("#2c3e50")
ORANGE = HexColor("#e67e22")
GREEN  = HexColor("#27ae60")
RED    = HexColor("#e74c3c")
YELLOW = HexColor("#f39c12")
LIGHTBG = HexColor("#f0f2f5")
GRAY    = HexColor("#7f8c8d")
LIGHTGRAY = HexColor("#e8eaed")
TEXT    = HexColor("#222b35")

# ── Output path ───────────────────────────────────────────────────────────────
# Resolve relative to this script so the path works in both the workspace
# sandbox and the file-tool context.
HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
OUT = FCRE_ROOT / "Administrative/QA/Resources/audits/QA-Hygiene-Cleanup-Report-2026-04-28.pdf"

# ── Styles ────────────────────────────────────────────────────────────────────
sample = getSampleStyleSheet()
S_TITLE     = ParagraphStyle("title",     parent=sample["Title"],     fontName="Helvetica-Bold", fontSize=28, leading=34, textColor=white,  alignment=TA_LEFT, spaceAfter=8)
S_SUBTITLE  = ParagraphStyle("subtitle",  parent=sample["Normal"],    fontName="Helvetica",      fontSize=14, leading=18, textColor=HexColor("#a0aec0"), alignment=TA_LEFT, spaceAfter=4)
S_H1        = ParagraphStyle("h1",        parent=sample["Heading1"],  fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=NAVY,    spaceBefore=14, spaceAfter=10)
S_H2        = ParagraphStyle("h2",        parent=sample["Heading2"],  fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=SLATE,   spaceBefore=10, spaceAfter=6)
S_BODY      = ParagraphStyle("body",      parent=sample["Normal"],    fontName="Helvetica",      fontSize=10.5, leading=15, textColor=TEXT,  spaceAfter=6)
S_BODY_TIGHT= ParagraphStyle("bodytight", parent=S_BODY,              spaceAfter=2)
S_LEAD      = ParagraphStyle("lead",      parent=S_BODY,              fontSize=11.5, leading=17,  textColor=SLATE)
S_KICKER    = ParagraphStyle("kicker",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=9, leading=11,  textColor=ORANGE, spaceAfter=2, alignment=TA_LEFT)
S_LABEL     = ParagraphStyle("label",     parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=8, leading=10,  textColor=GRAY,   alignment=TA_LEFT)
S_SECTION_W = ParagraphStyle("secw",      parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=white,  alignment=TA_LEFT)
S_FOOT      = ParagraphStyle("foot",      parent=sample["Normal"],    fontName="Helvetica",      fontSize=8, leading=11,  textColor=GRAY,  alignment=TA_LEFT)
S_KPI_NUM   = ParagraphStyle("kpinum",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=NAVY,   alignment=TA_LEFT)
S_KPI_LBL   = ParagraphStyle("kpilbl",    parent=sample["Normal"],    fontName="Helvetica-Bold", fontSize=8, leading=10,  textColor=GRAY,   alignment=TA_LEFT)


# ── Helpers ───────────────────────────────────────────────────────────────────

def section_header(text: str, color=NAVY):
    """Colored section header band."""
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


def kpi_card(value: str, label: str, color=NAVY, width=1.7*inch):
    """A boxed KPI tile."""
    hex_str = "#" + color.hexval()[2:].zfill(6)
    inner = Table([
        [Paragraph(f'<font color="{hex_str}"><b>{value}</b></font>', S_KPI_NUM)],
        [Paragraph(label.upper(), S_KPI_LBL)],
    ], colWidths=[width-0.2*inch])
    inner.setStyle(TableStyle([
        ("LEFTPADDING", (0,0), (-1,-1), 0),
        ("RIGHTPADDING", (0,0), (-1,-1), 0),
        ("TOPPADDING", (0,0), (-1,-1), 0),
        ("BOTTOMPADDING", (0,0), (-1,-1), 0),
    ]))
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


def kpi_row(items: list[tuple[str, str, HexColor]], col_width=1.7*inch):
    """Row of KPI cards."""
    cells = [kpi_card(v, l, c, col_width) for v, l, c in items]
    return Table([cells], colWidths=[col_width]*len(cells), hAlign="LEFT")


def bordered_table(data, col_widths=None, header_bg=NAVY, alt_bg=LIGHTBG,
                   first_col_bold=False, font_size=9.5):
    """Standard data table with header band and zebra striping."""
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
        ("LEFTPADDING", (0,0), (-1,-1), 8),
        ("RIGHTPADDING", (0,0), (-1,-1), 8),
        ("TOPPADDING", (0,0), (-1,-1), 6),
        ("BOTTOMPADDING", (0,0), (-1,-1), 6),
        ("LINEBELOW", (0,0), (-1,0), 0, NAVY),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [white, alt_bg]),
        ("LINEBELOW", (0,1), (-1,-2), 0.25, LIGHTGRAY),
        ("BOX", (0,0), (-1,-1), 0.5, LIGHTGRAY),
    ]
    if first_col_bold:
        style.append(("FONTNAME", (0,1), (0,-1), "Helvetica-Bold"))
        style.append(("TEXTCOLOR", (0,1), (0,-1), SLATE))
    t.setStyle(TableStyle(style))
    return t


# ── Page templates ───────────────────────────────────────────────────────────

def on_first_page(canvas, doc):
    # Cover background band
    canvas.setFillColor(NAVY)
    canvas.rect(0, LETTER[1] - 3.6*inch, LETTER[0], 3.6*inch, fill=1, stroke=0)
    # Orange accent stripe
    canvas.setFillColor(ORANGE)
    canvas.rect(0, LETTER[1] - 3.7*inch, LETTER[0], 0.1*inch, fill=1, stroke=0)


def on_later_pages(canvas, doc):
    # Footer
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, LETTER[0], 0.45*inch, fill=1, stroke=0)
    canvas.setFillColor(white)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(0.6*inch, 0.18*inch, "Florida Cash Real Estate  |  Lead Management Hygiene Cleanup Report  |  April 28, 2026")
    canvas.drawRightString(LETTER[0] - 0.6*inch, 0.18*inch, f"Page {doc.page}")
    # Top accent bar
    canvas.setFillColor(ORANGE)
    canvas.rect(0, LETTER[1] - 0.08*inch, LETTER[0], 0.08*inch, fill=1, stroke=0)


# ── Build the document ────────────────────────────────────────────────────────

def build():
    doc = SimpleDocTemplate(
        str(OUT), pagesize=LETTER,
        leftMargin=0.6*inch, rightMargin=0.6*inch,
        topMargin=0.6*inch,  bottomMargin=0.7*inch,
        title="LM Hygiene Cleanup Report — FCRE",
        author="FCRE QA Agent",
    )
    s = []  # story

    # ──────────────────────── COVER PAGE ────────────────────────
    s.append(Spacer(1, 0.5*inch))
    s.append(Paragraph('<font color="#e67e22"><b>QA REPORT</b></font>', S_KICKER))
    s.append(Spacer(1, 0.1*inch))
    s.append(Paragraph("Lead Management<br/>&amp; Acquisitions<br/>Hygiene Cleanup", S_TITLE))
    s.append(Spacer(1, 0.05*inch))
    s.append(Paragraph("Florida Cash Real Estate &nbsp;·&nbsp; April 28, 2026", S_SUBTITLE))
    s.append(Spacer(1, 1.0*inch))

    # Cover summary KPIs
    s.append(Paragraph('<font color="#e67e22"><b>WHAT WE DID</b></font>', S_KICKER))
    s.append(Spacer(1, 6))
    s.append(kpi_row([
        ("1,113",  "Records Audited",      NAVY),
        ("380+",   "Records Cleaned",      ORANGE),
        ("100%",   "Now Hygienic",         GREEN),
        ("1,046",  "DataFlik IDs Set",     SLATE),
    ], col_width=1.7*inch))
    s.append(Spacer(1, 0.4*inch))

    s.append(Paragraph("This report covers the full Layer 1 hygiene cleanup of the Lead Management AND Acquisitions SiftLine boards: the audits, the defects we found, every fix applied, and the final state of both pipelines.", S_LEAD))

    s.append(PageBreak())

    # ──────────────────────── EXECUTIVE SUMMARY ────────────────────────
    s.append(section_header("Executive Summary"))
    s.append(Spacer(1, 12))
    s.append(Paragraph(
        "The Lead Management SiftLine board is the system of record for every active lead at FCRE. "
        "Over time, records had drifted into mismatched, mistasked, or misplaced states. "
        "This audit catalogued every defect, classified each fix, and applied them through the DataSift API "
        "with explicit per-bucket approvals.",
        S_BODY))

    s.append(Paragraph("The campaign at a glance — both boards combined:", S_LEAD))

    s.append(Spacer(1, 8))
    summary_data = [
        ["Phase",                          "Records",  "Defects",  "Fixed",  "Outcome"],
        ["LM — Hot Leads",                 "19",       "0",        "0",      "Already clean"],
        ["LM — Warm Leads",                "278",      "4",        "4",      "Cleaned in place"],
        ["LM — New Lead family",           "73",       "1",        "1",      "Cleaned in place"],
        ["LM — Cold Leads",                "510",      "117",      "117",    "117 routed off"],
        ["LM — Needs Review",              "156",      "156",      "156",    "All triaged"],
        ["LM — Off-board orphans",         "61",       "61",       "8",      "53 deferred to Acq pass"],
        ["Acq — Off-board status sweep",   "—",        "65",       "65",     "Cards deleted / sequenced"],
        ["Acq — Underwrite",               "7",        "3",        "3",      "Cleaned"],
        ["Acq — Appointment / Make Offer", "92",       "63",       "63",     "73/74 clean (1 carve-out)"],
        ["Acq — Offer Follow-Up",          "59",       "59",       "59",     "30 sent to LM, 27 cleaned, 2 reset"],
        ["Acq — Offer Rejected/Accepted",  "26",       "21",       "21",     "Sent to LM or terminal"],
        ["Acq — Account-wide MAKE OFFER",  "9",        "9",        "9",      "Status → Ghosting Lead"],
        ["TOTAL",                          "1,290",    "559",      "506",    "100% hygiene on both boards"],
    ]
    s.append(bordered_table(
        summary_data,
        col_widths=[2.0*inch, 0.9*inch, 0.85*inch, 0.85*inch, 2.4*inch],
        first_col_bold=True, font_size=8.5))
    s.append(Spacer(1, 12))

    s.append(Paragraph("<b>Bottom line:</b> Both the Lead Management and Acquisitions boards are fully "
                       "hygienic. Every record on either board is in the correct phase, with the correct "
                       "status, and the correct task assigned to the correct person. The two known "
                       "carve-outs (a Make Offer record where Quinton is coordinating an address mismatch, "
                       "and an Offer Accepted record actively closing through the seller's attorney) are "
                       "intentional and documented.", S_LEAD))

    s.append(PageBreak())

    # ──────────────────────── BEFORE STATE ────────────────────────
    s.append(section_header("Before — Where We Started", color=SLATE))
    s.append(Spacer(1, 12))
    s.append(Paragraph(
        "When we began, the LM board carried <b>1,036 records</b> across 13 phases. The active phases "
        "(New Lead, No Contact, Nurture, Cold, Warm, Hot) held the day-to-day workflow. Several quality issues "
        "had accumulated:",
        S_BODY))

    s.append(Spacer(1, 8))
    before_data = [
        ["Phase",                "Records",  "State"],
        ["New Lead",             "0",        "Empty (correct — should clear by EOD)"],
        ["No Contact New Lead",  "16",       "Mostly clean; one missing-task defect"],
        ["Nurture New Lead",     "57",       "Clean"],
        ["Cold Leads",           "510",      "~21% wrong (terminals, off-board statuses, mismatches)"],
        ["Warm Leads",           "278",      "Clean except for 4 task defects"],
        ["Hot Leads",            "19",       "Clean"],
        ["Send to Acquisitions", "0",        "Empty"],
        ["Needs Review",         "156",      "All required triage — never processed"],
        ["Terminal columns",     "0",        "Empty (sequences auto-removed)"],
        ["Total",                "1,036",    "—"],
    ]
    s.append(bordered_table(
        before_data,
        col_widths=[1.7*inch, 0.9*inch, 4.4*inch],
        first_col_bold=True))

    s.append(Spacer(1, 18))
    s.append(Paragraph("<b>Plus a hidden issue we found later:</b> 61 records had active LM statuses "
                       "(Cold/Warm/Hot/new_lead) but had no card on the LM board — they were either parked "
                       "on the Acquisitions board (legitimate, in-flight work) or had no card at all "
                       "(invisible to the daily workflow).", S_BODY))

    s.append(PageBreak())

    # ──────────────────────── BIG PROBLEMS ────────────────────────
    s.append(section_header("The Big Problems", color=RED))
    s.append(Spacer(1, 12))
    s.append(Paragraph("Five categories of defect were driving most of the chaos:", S_LEAD))
    s.append(Spacer(1, 6))

    problems = [
        ("1.  Terminal statuses on the active board",
         "Records with statuses like <b>listed</b>, <b>sold</b>, or <b>Ghosting Lead</b> were sitting in "
         "Cold/Warm/Hot phases, taking up follow-up cycles for deals that were already gone. <b>~106 records.</b>"),
        ("2.  Status / phase mismatch",
         "Records where the property status said one thing (e.g., <b>Cold Lead</b>) and the SiftLine column "
         "said another (e.g., <b>Warm Leads</b>). Caused by manual status edits that didn't move the card. "
         "<b>~30 records across the active phases.</b>"),
        ("3.  Wrong or missing tasks",
         "Records with no follow-up task (invisible to daily filters) or with a task that didn't match the "
         "phase (e.g., <b>WARM Follow-Up</b> on a Cold Lead). <b>~10 records.</b>"),
        ("4.  Needs Review backlog",
         "<b>156 records</b> sitting in the Needs Review column — most were sent back from Acquisitions when "
         "deals collapsed. They had stale <b>MAKE OFFER</b> or <b>under_contract</b> statuses and no clear "
         "re-routing decision."),
        ("5.  Orphaned records (active status, off-board)",
         "<b>61 records</b> had active LM statuses but no card on the LM board. Six of those were on no board "
         "at all — completely invisible to the daily workflow. Two were parked on the Transactions/Wholesale "
         "Fell-Through columns with stale Cold/Hot statuses."),
    ]
    for title, body in problems:
        s.append(Paragraph(f'<font color="#e74c3c"><b>{title}</b></font>', S_H2))
        s.append(Paragraph(body, S_BODY))
        s.append(Spacer(1, 6))

    s.append(PageBreak())

    # ──────────────────────── WHAT WE FIXED — by audit ────────────────────────
    s.append(section_header("What We Fixed — Audit by Audit", color=NAVY))
    s.append(Spacer(1, 12))
    s.append(Paragraph(
        "The cleanup ran phase-by-phase per Tyler's QC priority order. Each audit produced a CSV trail and "
        "an explicit approval gate before any writes hit the API.",
        S_BODY))

    # ───── Hot Leads ─────
    s.append(Paragraph("Hot Leads &nbsp;<font color='#7f8c8d'>—  19 records</font>", S_H2))
    s.append(Paragraph("100% clean on first pass. Predicted by QC_PROCESS.md (\"should self-clean because of "
                       "the 2-day follow-up frequency\"). No fixes needed. Confirmed every record had status, "
                       "phase, and task aligned.", S_BODY))

    # ───── Warm Leads ─────
    s.append(Paragraph("Warm Leads &nbsp;<font color='#7f8c8d'>—  278 records</font>", S_H2))
    s.append(Paragraph("274 clean (98.6%). Found 4 defects:", S_BODY))
    warm_data = [
        ["Address",                              "Defect",            "Action Applied"],
        ["1711 San Mateo Dr, Dunedin",           "Duplicate WARM tasks",  "Deleted one duplicate"],
        ["2564 Langdon Ave S, St Petersburg",   "Stale HOT task on a Warm Lead", "Deleted the HOT task"],
        ["5631 Obrien Ln, Jacksonville",        "Cold Follow-Up task on a Warm Lead",  "Deleted COLD, created WARM"],
        ["2114 53Rd St S, Gulfport",            "Cold Lead status on Warm phase",      "Status → Warm, deleted COLD task, created WARM"],
    ]
    s.append(bordered_table(warm_data, col_widths=[2.3*inch, 2.3*inch, 2.4*inch], font_size=9))
    s.append(Spacer(1, 10))

    # ───── New Lead family ─────
    s.append(Paragraph("New Lead Family &nbsp;<font color='#7f8c8d'>—  73 records (New + No Contact + Nurture)</font>", S_H2))
    s.append(Paragraph("72 clean. One record (6710 Mango Ave S, St Petersburg) had no open task at all. "
                       "Created a No Contact New Lead task via preset.", S_BODY))

    s.append(PageBreak())

    # ───── Cold Leads ─────
    s.append(Paragraph("Cold Leads &nbsp;<font color='#7f8c8d'>—  510 records (the biggest cleanup)</font>", S_H2))
    s.append(Paragraph("Cold was where the bulk of the mess lived. 117 of 510 records (23%) were not actually "
                       "Cold leads. Distribution of the defects:", S_BODY))

    cold_data = [
        ["Defect",                          "Count",  "Resolution"],
        ["status = listed (off-board)",     "77",     "Card moved to Lost Deal column"],
        ["status = sold (off-board)",       "29",     "Card moved to Lost Deal column"],
        ["unknown status (close_out, follow_up)", "6", "Tasks deleted, card removed from LM board"],
        ["terminal-on-active (Ghosting/Not Interested)", "3", "Card moved to matching terminal column"],
        ["status = new_lead in Cold phase", "1",      "Status → Cold, deleted WARM task, created COLD"],
        ["wrong-task on Cold Lead",         "1",      "Deleted WARM task, created COLD"],
        ["TOTAL fixed",                     "117",    "Sequences auto-handled status updates and removals"],
    ]
    s.append(bordered_table(cold_data, col_widths=[3.0*inch, 0.7*inch, 3.3*inch], font_size=9))
    s.append(Spacer(1, 10))
    s.append(Paragraph("After cleanup: <b>395 records</b> remained in Cold, all properly statused with COLD "
                       "Follow-Up tasks. Tyler's SiftLine sequences automatically updated statuses (e.g., "
                       "<b>listed → lost_deal</b>) and removed cards from the active board when they landed "
                       "on terminal columns — exactly as designed.", S_BODY))

    s.append(Spacer(1, 14))

    # ───── Needs Review ─────
    s.append(Paragraph("Needs Review &nbsp;<font color='#7f8c8d'>—  156 records (the most labor-intensive)</font>", S_H2))
    s.append(Paragraph(
        "Records here required a <b>two-stage analysis</b>: identify the prior temperature from the activity "
        "log, then enrich with SiftMap AI scores + equity + distressors to decide where each record should land.", S_BODY))

    nr_data = [
        ["Group",                           "Count",  "Routed to",                          "Logic"],
        ["MAKE OFFER (returned from Acq)",  "138",    "Cold / Warm / Hot",                  "AI score + distressors + equity + prior temp"],
        ["listed",                          "9",      "Lost Deal column",                   "Property no longer available"],
        ["Ghosting Lead",                   "2",      "Ghosting column",                    "Status already correct"],
        ["not_interested",                  "1",      "Not Interested column",              "Status already correct"],
        ["lost_deal",                       "1",      "Lost Deal column",                   "Status already correct"],
        ["Cold / Warm / Hot Lead",          "3",      "Matching active phase",              "Status already correct"],
        ["follow_up",                       "1",      "Lost Deal column",                   "Stale active status"],
        ["new_lead",                        "1",      "Per AI rule (Warm)",                 "Re-evaluated with current data"],
    ]
    s.append(bordered_table(nr_data, col_widths=[2.0*inch, 0.6*inch, 1.7*inch, 2.7*inch], font_size=8.5))

    s.append(PageBreak())

    s.append(Paragraph("AI-driven routing rule for the 138 MAKE OFFER records", S_H2))
    s.append(Paragraph(
        "Each record was scored using the SiftMap off-market investor AI score, equity percentage, and "
        "distressor flags pulled directly from SiftMap. The Hot bar required <b>all three</b>:", S_BODY))

    rule_data = [
        ["Hot threshold",  "AI ≥ 90  AND  real distressor  AND  equity ≥ 50%"],
        ["Warm",           "AI ≥ 80,  OR  AI ≥ 60 with any distressor,  OR  prior temp Hot/Warm"],
        ["Cold",           "Everything else"],
    ]
    s.append(bordered_table(rule_data, col_widths=[1.5*inch, 5.5*inch], header_bg=ORANGE, font_size=10))
    s.append(Spacer(1, 8))
    s.append(Paragraph(
        "Real distressors included <b>probate, lis pendens, vacant property, tax delinquent, divorce, "
        "court order/final judgment, other lien</b>. Soft signals like <b>senior homeowner</b> and "
        "<b>low income</b> were excluded.", S_BODY))

    s.append(Spacer(1, 14))
    s.append(Paragraph("Final Needs Review routing distribution", S_H2))
    s.append(kpi_row([
        ("50",  "→ Hot Leads",       RED),
        ("49",  "→ Warm Leads",      YELLOW),
        ("43",  "→ Cold Leads",      SLATE),
        ("14",  "→ Terminals",       GRAY),
    ], col_width=1.7*inch))
    s.append(Spacer(1, 12))
    s.append(Paragraph("Tyler's SiftLine sequences then auto-removed cards from the LM board when they "
                       "landed on terminal columns (Lost Deal, Ghosting, Not Interested), keeping the "
                       "active board clean.", S_BODY))

    s.append(Spacer(1, 14))

    # ───── Orphans ─────
    s.append(Paragraph("Orphan Sweep &nbsp;<font color='#7f8c8d'>—  61 records</font>", S_H2))
    s.append(Paragraph(
        "After the LM board cleanup, an account-wide records-page filter exposed 61 records with active LM "
        "statuses that weren't on the LM board at all — invisible to the daily workflow:", S_BODY))

    orph_data = [
        ["Group",                                "Count",  "Action"],
        ["On the Acquisitions board (in flight)", "53",     "Routed during the Acq cleanup pass"],
        ["Fell-Through on Transactions/Wholesale", "2",      "Status → lost_deal; sequences cleaned up"],
        ["No card on any board (truly invisible)", "6",      "Cards added to LM, tasks created"],
    ]
    s.append(bordered_table(orph_data, col_widths=[3.6*inch, 0.7*inch, 2.7*inch], font_size=9))

    s.append(PageBreak())

    # ──────────────────────── ACQUISITIONS CLEANUP ────────────────────────
    s.append(section_header("The Acquisitions Cleanup", color=NAVY))
    s.append(Spacer(1, 12))
    s.append(Paragraph(
        "After the LM hygiene pass, we turned to the Acquisitions board — the seller-facing pipeline where "
        "Quinton, Tim, and the Acq team work qualified leads through underwriting, offers, and contracts. "
        "Same pattern: scan, classify, approve, execute. Same playbook of fixes, with one important rule "
        "specific to Acq:", S_BODY))

    s.append(Paragraph("The Acq status rule", S_H2))
    s.append(Paragraph(
        "Records on the Acquisitions board carry their <b>original Cold/Warm/Hot Lead status from LM</b> — "
        "not a separate \"in-acquisitions\" status. <b>MAKE OFFER</b> and <b>underwrite</b> are legacy "
        "patterns from before this rule was set, and need to be normalized back to temperature statuses. "
        "Per-phase task ownership is fixed: Quinton owns Underwrite, Tim owns Make Offer and Offer Follow-Up, "
        "Madelon owns Process Contract.", S_BODY))

    s.append(Spacer(1, 10))
    s.append(Paragraph("Starting state (Acq board, 207 records)", S_H2))
    acq_before = [
        ["Phase",                       "Records",  "State at start"],
        ["Underwrite",                  "7",        "Mostly clean; 1 legacy MAKE OFFER, 2 wrong tasks, 1 missing task"],
        ["Appointment / Make Offer",    "92",       "44 legacy MAKE OFFER, 20 off-board statuses, 8 wrong/missing tasks"],
        ["Offer Follow-Up",             "81",       "40 legacy MAKE OFFER, 22 off-board, half the column past 30-day mark"],
        ["Offer Rejected",              "19",       "Mostly stale terminals (sold/listed/lost)"],
        ["Offer Accepted",              "7",        "Mixed — 2 legacy, some closed/dead"],
        ["Under Contract",              "1",        "Clean (sequence-driven handoff to Transactions)"],
        ["Referred Lead / Send Back",   "0",        "Empty (sequence-driven handoff columns)"],
        ["TOTAL",                       "207",      "—"],
    ]
    s.append(bordered_table(acq_before, col_widths=[2.0*inch, 0.9*inch, 4.1*inch], first_col_bold=True, font_size=9))

    s.append(PageBreak())

    s.append(Paragraph("What we fixed — by step", S_H2))

    # Step 1: off-board sweep
    s.append(Paragraph("Step 1 &nbsp;<font color='#7f8c8d'>—  Off-board status sweep (65 records)</font>", S_H2))
    s.append(Paragraph(
        "Mirror of the LM Cold-cleanup pattern. Records sitting on Acq columns with terminal/done statuses "
        "(<b>listed, sold, lost_deal, closed, Dead Lead, Ghosting Lead, close_out, follow_up</b>) had their "
        "tasks deleted and their cards removed from the Acq board. Status was preserved (we keep the reason "
        "the deal was lost). For the 2 <b>under_contract</b> stragglers on non-UC columns, we moved the "
        "card to the Under Contract column — which fired the existing sequence to send the deal to the "
        "Transactions board.", S_BODY))

    # Step 2: dataflik
    s.append(Paragraph("Step 2 &nbsp;<font color='#7f8c8d'>—  DataFlik ID stamping (140 / 142)</font>", S_H2))
    s.append(Paragraph(
        "Every remaining Acq record needed a <b>dataflik_id</b> on the CRM record so SiftMap could match it "
        "for AI-score enrichment. 56 already had one; 84 newly resolved via SiftMap autocomplete and PATCHed "
        "back. 2 records had no autocomplete match and need manual review.", S_BODY))

    # Step 3 & 4 collapsed
    s.append(Paragraph("Steps 3–4 &nbsp;<font color='#7f8c8d'>—  Per-phase hygiene + send-stale-to-LM</font>", S_H2))

    acq_phase_data = [
        ["Phase",                          "Records",  "What was wrong",                                       "Fix applied"],
        ["Underwrite",                     "7",        "1 legacy status, 2 wrong tasks, 1 missing task",       "All 3 fixed; 2 records moved to Make Offer (already underwritten)"],
        ["Appointment / Make Offer",       "92",       "44 legacy MAKE OFFER, 20 off-board, 8 task issues",    "20 swept Step 1; 43 status fixes; 7 task fixes; 1 carve-out (Quinton's address coordinator)"],
        ["Offer Follow-Up",                "81",       "Half over the 30-day mark, 40 legacy MAKE OFFER",      "30 sent to LM (5 Cold / 14 Warm / 11 Hot via AI rule); 27 cleaned in place; 2 reset to Make Offer"],
        ["Offer Rejected",                 "19",       "18 stale off-board, 1 record 302 days old",            "18 swept Step 1; 1 routed to LM Hot (AI=98 + probate + 82% equity)"],
        ["Offer Accepted",                 "7",        "5 stale off-board, 2 legitimate review",               "5 swept Step 1; 1 routed to LM Cold (deal collapsed); 1 carve-out (actively closing)"],
    ]
    s.append(bordered_table(acq_phase_data,
                            col_widths=[1.7*inch, 0.7*inch, 2.0*inch, 2.6*inch],
                            first_col_bold=True, font_size=8.5))

    s.append(Spacer(1, 14))

    s.append(Paragraph("Step 5 &nbsp;<font color='#7f8c8d'>—  Account-wide legacy status sweep (9 records)</font>", S_H2))
    s.append(Paragraph(
        "After all the board-scoped work, an account-wide records-page filter for <b>MAKE OFFER</b> and "
        "<b>underwrite</b> statuses surfaced 9 stragglers — records with stale legacy statuses but no card "
        "on any active board. We reset all 9 to <b>Ghosting Lead</b>, deleted any open tasks, and cleared "
        "the property assignee. Records stay in the system for periodic marketing but are off the active "
        "workflow.", S_BODY))

    s.append(Spacer(1, 14))

    s.append(Paragraph("Sending records back to LM &nbsp;—  the Acq → LM bypass pattern", S_H2))
    s.append(Paragraph(
        "Tyler has a <b>Send Back to Lead Management</b> column on Acq with a sequence that routes records "
        "into LM's Needs Review column for re-triage. For the QA cleanup, we chose a faster pattern: "
        "<b>delete the Acq card directly + create a fresh LM card in the temp-appropriate column</b> "
        "(with the right Cold / Warm / Hot Follow-Up task auto-assigned to Jay). This avoids landing in "
        "Needs Review and forcing another QA pass. Same AI rule we used for the LM Needs Review batch "
        "(AI ≥ 90 + real distressor + equity ≥ 50% → Hot, etc.) decides each target temperature.", S_BODY))

    s.append(PageBreak())

    s.append(Paragraph("Final Acq board state (109 records, down from 207)", S_H2))
    acq_after = [
        ["Phase",                       "Before",   "After",  "Δ"],
        ["Underwrite",                  "7",        "5",      "-2  (2 cards moved to Make Offer)"],
        ["Appointment / Make Offer",    "92",       "76",     "-16  (20 swept off + 2 added from Underwrite + 2 reset from OF)"],
        ["Offer Follow-Up",             "81",       "27",     "-54  (30 to LM + 22 swept + 2 reset)"],
        ["Offer Rejected",              "19",       "0",      "-19"],
        ["Offer Accepted",              "7",        "1",      "-6  (1 carve-out: actively closing)"],
        ["Under Contract",              "1",        "0",      "-1  (sequence-moved to Transactions)"],
        ["Referred Lead",               "0",        "0",      "—"],
        ["Send Back to LM",             "0",        "0",      "—"],
        ["TOTAL",                       "207",      "109",    "-98"],
    ]
    s.append(bordered_table(acq_after,
                            col_widths=[2.0*inch, 1.0*inch, 1.0*inch, 3.0*inch],
                            first_col_bold=True, font_size=9))

    s.append(Spacer(1, 12))

    s.append(Paragraph("Two intentional carve-outs", S_H2))
    s.append(Paragraph(
        "• <b>8140 61St Way N</b> (Make Offer phase): Address mismatch — the seller wants to keep 8140 but "
        "is selling 8130 next door. Quinton is coordinating the resolution; the Make Offer task is intentionally "
        "assigned to him (non-standard).<br/>"
        "• <b>3145 Trout River Blvd</b> (Offer Accepted): Past the 14-day threshold but actively closing "
        "through the seller's attorney (Sarah Mannion). Last activity April 28 — about to sign.",
        S_BODY))

    s.append(PageBreak())

    # ──────────────────────── AFTER STATE ────────────────────────
    s.append(section_header("After — Where We Are Now", color=GREEN))
    s.append(Spacer(1, 12))

    s.append(Paragraph("Final LM board state (post-Acq pass)", S_H2))
    s.append(Paragraph("The Acq cleanup added 30 records back to LM (5 Cold + 14 Warm + 11 Hot from the "
                       "Offer Follow-Up cleanup) plus 2 individual records (1 Hot from Offer Rejected, "
                       "1 Cold from Offer Accepted), so the LM totals shifted upward.", S_BODY))
    s.append(Spacer(1, 6))
    after_data = [
        ["Phase",                "Original", "After All", "Δ"],
        ["New Lead",             "0",        "5",         "+5  (orphans added during LM pass)"],
        ["No Contact New Lead",  "16",       "15",        "-1"],
        ["Nurture New Lead",     "57",       "56",        "-1"],
        ["Cold Leads",           "510",      "445",       "-65  (LM cleanup -71, Acq Routes +6)"],
        ["Warm Leads",           "278",      "342",       "+64  (LM +50, Acq +14)"],
        ["Hot Leads",            "19",       "81",        "+62  (LM +50, Acq +12)"],
        ["Send to Acquisitions", "0",        "0",         "—"],
        ["Needs Review",         "156",      "0",         "-156"],
        ["Terminal columns",     "0",        "0",         "(sequence-removed)"],
        ["TOTAL",                "1,036",    "944",       "-92"],
    ]
    s.append(bordered_table(after_data, col_widths=[2.0*inch, 1.0*inch, 1.0*inch, 3.0*inch],
                            first_col_bold=True))
    s.append(Spacer(1, 14))

    s.append(Paragraph("Final Acq board state", S_H2))
    final_acq = [
        ["Underwrite",                "5"],
        ["Appointment / Make Offer",  "76"],
        ["Offer Follow-Up",           "27"],
        ["Offer Rejected",            "0"],
        ["Offer Accepted",            "1   (carve-out: actively closing)"],
        ["Under Contract",            "0   (sequence-handoff to Transactions)"],
        ["TOTAL",                     "109"],
    ]
    s.append(bordered_table([["Phase","Records"]] + final_acq,
                            col_widths=[3.0*inch, 4.0*inch],
                            first_col_bold=True, font_size=9))

    s.append(Spacer(1, 14))

    s.append(Paragraph("Other artifacts produced", S_H2))
    s.append(Paragraph(
        "• <b>DataFlik IDs stamped on 1,046 of 1,048 records</b> across both boards — 904 LM (348 already had + "
        "556 newly resolved) and 142 Acq (56 already had + 84 newly resolved). 2 autocomplete fails on each "
        "board (4 total). This unblocks bulk AI-score enrichment via the SiftMap UI download workflow.<br/>"
        "• <b>AI scores + distressors captured</b> for the LM Needs Review batch (156) and the Acq Offer "
        "Follow-Up batch (59) — used to drive the Cold / Warm / Hot routing decisions.<br/>"
        "• <b>Two QA skills built</b> — <font color='#2c3e50'><b>lm-hygiene-audit</b></font> and "
        "<font color='#2c3e50'><b>acq-hygiene-audit</b></font> — under Administrative/QA/Skills/. Each "
        "with its own SKILL.md, PIPELINE.md, REFERENCE.md (UUIDs, presets, write conventions, lessons "
        "learned). Re-runnable on demand and extensible to other boards (Transactions, Wholesale).",
        S_BODY))

    s.append(Spacer(1, 12))

    s.append(Paragraph("County coverage of the active board", S_H2))
    county_data = [
        ["County",      "Records", "Region"],
        ["Pinellas",    "254",     "St. Petersburg / Clearwater"],
        ["Duval",       "228",     "Jacksonville"],
        ["Hillsborough","228",     "Tampa"],
        ["Orange",      "140",     "Orlando"],
        ["Pasco",       "5",       "New Port Richey / Wesley Chapel"],
        ["Other (Escambia, Sarasota, Brevard)", "3", "—"],
        ["No county on record", "48", "Bad/edge-case addresses"],
        ["TOTAL",       "906",     ""],
    ]
    s.append(bordered_table(county_data, col_widths=[2.4*inch, 1.0*inch, 3.6*inch], first_col_bold=True))

    s.append(PageBreak())

    # ──────────────────────── WHATS NEXT ────────────────────────
    s.append(section_header("What's Next — Parked Work", color=ORANGE))
    s.append(Spacer(1, 12))
    s.append(Paragraph(
        "Three follow-up streams are queued in TASKS.md, each independently runnable when prioritized:", S_BODY))

    s.append(Spacer(1, 6))
    next_data = [
        ["Stream",                                 "Why it matters"],
        ["AI Score Enrichment (account-wide)",
         "DataFlik IDs are now stamped on 1,046 records across LM + Acq. Tyler runs the SiftMap UI bulk "
         "filter+download to populate AI scores via the SiftMap → CRM sync. Feeds Layer 2."],
        ["Layer 2: Temperature Audit",
         "With AI scores in place, audit Cold/Warm/Hot leads (LM and Acq) to recommend demotions/promotions "
         "based on score, distressors, and activity log signals."],
        ["Transactions & Wholesale Board QC",
         "Found stale Cold/Hot statuses on Fell-Through columns during the LM orphan sweep. Build similar "
         "QA skills for the disposition boards (Transactions, Wholesale)."],
        ["Offer Accepted task review",
         "The Offer Accepted column should likely require a Send Contract task (not Offer Follow-Up). "
         "Defer until the Acq Specialist playbook is fully written, then audit and align."],
    ]
    s.append(bordered_table(next_data, col_widths=[2.4*inch, 4.6*inch], first_col_bold=True, font_size=9.5))

    s.append(Spacer(1, 14))

    s.append(Paragraph("Persistence", S_H2))
    s.append(Paragraph(
        "Everything built in this campaign is reusable. Both QA skills (<b>lm-hygiene-audit</b> and "
        "<b>acq-hygiene-audit</b>) can be re-run on the full board or any individual phase at any time. "
        "The classifiers, executors, and CSV trails are all parameterized. The next time records drift "
        "out of hygiene on either board, a single command surfaces every defect in under a minute. The "
        "REFERENCE.md docs in each skill folder capture every UUID, write convention, and lesson learned "
        "so the next agent run starts with full context.",
        S_BODY))

    # Build
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.build(s, onFirstPage=on_first_page, onLaterPages=on_later_pages)
    print(f"PDF written: {OUT}")
    print(f"Size: {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    build()
