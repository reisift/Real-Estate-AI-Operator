---
name: lm-hygiene-audit
description: Full Lead Management QA pipeline for Florida Cash Real Estate. Scans every record on the LM SiftLine board for hygiene defects (status vs. phase vs. task mismatches, missing/duplicate tasks, terminal statuses on active phases), produces a CSV trail, and applies fixes through the DataSift API with explicit approval gates. Also handles Needs Review triage (activity-log prior-temp lookup + SiftMap AI score / equity / distressor enrichment + AI-driven Cold/Warm/Hot routing), off-board orphan cleanup, DataFlik ID stamping for bulk SiftMap enrichment, branded PDF report generation, AND a weekly read-only QC summary that posts to the #quality-assurance Slack channel. Trigger for "run the LM hygiene audit", "audit the lead management pipeline", "scan the LM board", "clean up Needs Review", "route the records that came back from Acquisitions", "stamp DataFlik IDs on the leads", "find orphaned records on the records page", "build the QA report", "run lead manager QA", "run the weekly QC", "Monday morning QC check", "post the weekly QC to Slack", or any request to inspect/clean the LM board. Approval-gated — the agent never writes to DataSift without Tyler's explicit go-ahead per finding bucket. The weekly QC scan is read-only and safe to run unsupervised.
---

# Lead Manager QA — Full Pipeline

**Department:** Administrative / QA
**Last Updated:** April 28, 2026

---

## What This Skill Does

Comprehensive QA for the Lead Management SiftLine board. Six capabilities that compose into the FCRE Lead Manager QA workflow:

1. **Hygiene audit (Layer 1)** — scans every record on every LM phase, classifies defects, produces a CSV.
2. **Needs Review triage** — for records returned from Acquisitions, looks back through the activity log for the prior temperature, enriches with SiftMap AI scores + equity + distressor data, and applies an approved Cold/Warm/Hot routing rule.
3. **Off-board orphan sweep** — finds records with active LM statuses (Cold/Warm/Hot/etc.) that aren't on the LM board, classifies why (on Acquisitions / on terminal column / no card at all), and applies the right fix per category.
4. **DataFlik ID stamping** — for every LM record missing a `dataflik_id`, resolves via SiftMap autocomplete and PATCHes it back to the CRM. Unblocks bulk SiftMap UI enrichment for AI scores.
5. **CSV-driven executor** — reads any audit/routing CSV and applies card moves, status updates, task creates/deletes via the DataSift API. Resumable on partial failure.
6. **Branded PDF report** — produces a multi-page FCRE-branded PDF documenting before/after, defects found, fixes applied, parked work.

The skill is approval-gated — every write to DataSift requires explicit Tyler sign-off per finding bucket. Default mode is dry-run.

---

## Files in This Skill

| File | Purpose |
|---|---|
| `SKILL.md` | This file — trigger surface and capabilities |
| `PIPELINE.md` | The runbook — step-by-step command sequence for each scenario |
| `REFERENCE.md` | LM column UUIDs, task preset UUIDs, write conventions, lessons learned |
| `audit.py` | Hygiene scanner. Scans LM board (full or per-phase), classifies defects, outputs CSV |
| `weekly_qc_summary.py` | Read-only weekly QC. Scans LM + Acq boards, prints Slack-markdown summary to stdout. Designed for the Monday-morning QC ritual. |
| `execute.py` | Generic CSV-driven executor for hygiene-fix CSVs (auto-fix queue) |
| `lookup_prev_status.py` | For Needs Review records, walks activity log to find prior lead temperature |
| `enrich_needs_review.py` | Pulls SiftMap AI scores + equity + distressors for Needs Review records, writes back to CRM |
| `build_needs_review_routing.py` | Applies the Cold/Warm/Hot routing rule, produces routing CSV |
| `execute_routing.py` | Reads a routing CSV and fires the card moves |
| `stamp_dataflik.py` | Resolves and stamps DataFlik IDs on every LM record missing one |
| `build_report_pdf.py` | Builds the FCRE-branded cleanup PDF report |

---

## Status → Phase → Task Mapping (the audit's source of truth)

| Property Status | Expected Phase(s) | Expected Task |
|---|---|---|
| `new_lead` | New Lead | Call New Lead |
| `No Contact New Lead` | No Contact New Lead **or** Nurture New Lead | matching task |
| `Cold Lead` | COLD Leads (Qualified) | COLD Follow-Up |
| `Warm Lead` | WARM Leads (Qualified) | WARM Follow-Up |
| `Hot Lead` | HOT Leads (Qualified) | HOT Follow-Up |
| `Ghosting Lead` | Ghosting column | none |
| `Dead Lead` | Dead Lead column | none |
| `not_interested` | Not Interested column | none |
| `lost_deal` | Lost Deal column | none |
| `listed`, `sold`, `closed`, `under_contract`, `MAKE OFFER` | Should not be on LM board | — |

---

## Classification Buckets

Every record gets sorted into one of three buckets:

| Bucket | Meaning |
|---|---|
| `auto-fix` | Safe, mechanical correction (add/remove task, route terminal status to terminal column) |
| `review-needed` | Ambiguous — fix could go two ways, needs human judgment |
| `no-action` | Record is clean |

---

## Approval Gate

Tyler's rule: **no writes to DataSift without explicit approval per bucket.** Default every write call to `dry_run=True`. The flow is always:

1. Scan / enrich / classify → CSV + summary
2. Present summary grouped by issue type
3. Tyler approves a bucket (or specific records)
4. Agent executes the writes; logs to CSV

---

## How To Trigger This Skill

User phrases that should activate the workflow:
- "Run the LM hygiene audit"
- "Audit the lead management pipeline"
- "Scan the LM board"
- "Clean up Needs Review"
- "Route the records that came back from Acquisitions"
- "Stamp DataFlik IDs on the leads"
- "Find orphaned records on the records page"
- "Build the QA report"
- "Run lead manager QA"

---

## See Also

- `PIPELINE.md` — runbook with example commands per scenario
- `REFERENCE.md` — UUID library and write conventions
- `Administrative/QA/CLAUDE.md` — agent identity and rules
- `Acquisitions/Lead Manager/` — the Lead Manager role docs (LEAD_FLOW, DEFAULT_BUILD, QC_PROCESS)

---

*Referenced by: Administrative/QA/CLAUDE.md*
