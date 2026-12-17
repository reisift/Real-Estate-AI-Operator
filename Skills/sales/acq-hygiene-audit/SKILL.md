---
name: acq-hygiene-audit
description: Full Acquisitions QA pipeline for Florida Cash Real Estate. Audits the Acquisitions SiftLine board (Underwrite, Appointment / Make Offer, Offer Follow-Up, Offer Rejected, Offer Accepted, Under Contract, Referred Lead, Send Back to Lead Management), enforces the rule that all active Acq records carry a Cold/Warm/Hot Lead status (the original temperature from LM), validates phase-specific tasks (Underwrite Deal by Quentin in Underwrite; Make Offer by Tim in Appointment / Make Offer; Offer Follow-Up by Tim in Offer Follow-Up), sweeps off-board statuses (listed/sold/lost_deal/Dead/Ghosting/closed) off the board, stamps DataFlik IDs, and routes stale records back to LM at the AI-rule-determined temperature. Trigger for "audit the acquisitions board", "run acquisitions QC", "clean up acq make offer phase", "find acquisitions records that should be sent back to LM", "stamp dataflik on acq records", "fix legacy MAKE OFFER status records", or any request to inspect/clean the Acq board. Approval-gated — never writes to DataSift without Tyler's per-bucket sign-off.
---

# Acquisitions QA — Full Pipeline

**Department:** Administrative / QA
**Last Updated:** April 28, 2026

---

## What This Skill Does

Mirror of the LM hygiene pipeline, adapted to the Acquisitions board. Six capabilities:

1. **Off-board status sweep** — finds records with terminal/done statuses (`listed`, `sold`, `lost_deal`, `closed`, `Dead Lead`, `Ghosting Lead`, `not_interested`, `close_out`, `follow_up`) sitting on Acq columns. For most, deletes the card and clears tasks; for `under_contract` records, moves card to Under Contract column so the existing sequence sends them to Transactions board.

2. **Per-phase hygiene** — validates each phase has the right status (Cold/Warm/Hot) and the right task assigned to the right person:

   | Phase | Expected Status | Expected Task | Owner |
   |---|---|---|---|
   | Underwrite | Cold/Warm/Hot Lead | Underwrite Deal | Quentin |
   | Appointment / Make Offer | Cold/Warm/Hot Lead | Make Offer | Tim |
   | Offer Follow-Up | Cold/Warm/Hot Lead | Offer Follow-Up | Tim |
   | Offer Rejected | (transient — see send-back rule) | follow-up | — |
   | Offer Accepted | Cold/Warm/Hot Lead | (TBD — Send Contract) | — |
   | Under Contract | `under_contract` | Process Contract | Madelon |

3. **Legacy status fix** — converts `MAKE OFFER` and `underwrite` statuses (old patterns) back to Cold/Warm/Hot via activity-log prior-temperature lookup, defaulting to Cold when the record came from `new_lead`/`no contact new lead` history.

4. **Send-stale-records-to-LM** — records that overstay their welcome on Acq get routed back to LM at an AI-rule-determined temperature:

   | Phase | Threshold | Action when stale |
   |---|---|---|
   | Offer Follow-Up | >30 days | Move to LM, AI rule picks Cold/Warm/Hot |
   | Offer Rejected | >7 days | Move to LM |
   | Offer Accepted | >14 days | Move to LM (unless actively closing per message board) |

5. **DataFlik ID stamping** — for every record on Acq missing a `dataflik_id`, resolves via SiftMap autocomplete and PATCHes it back. Unblocks bulk SiftMap UI enrichment for AI scores.

6. **Account-wide legacy status sweep** — finds any record account-wide with `MAKE OFFER` or `underwrite` status not on Acq board, resets status (typically to `Ghosting Lead`), deletes tasks, clears assignee.

---

## Files in This Skill

| File | Purpose |
|---|---|
| `SKILL.md` | This file — trigger surface and capabilities |
| `PIPELINE.md` | Operator's runbook with command sequence per scenario |
| `REFERENCE.md` | Acq board UUIDs, preset UUIDs, write conventions, lessons learned |
| `acq_offboard_cleanup.py` | Sweep off-board statuses off Acq (Step 1 of any cleanup) |
| `acq_offer_followup_cleanup.py` | The big one — handle the OF column with stale-record routing |

Shared infrastructure used by both LM and Acq skills lives in `lm-hygiene-audit/` (because it was built there first):

| Shared file | Used by |
|---|---|
| `stamp_dataflik.py` | Both — accepts `--board lm` or `--board acq` |
| `build_report_pdf.py` | Both — produces a unified PDF |

---

## Approval Gate

Tyler's rule: **no writes to DataSift without explicit approval per bucket.** Default every write call to `dry_run=True`. Flow is always:

1. Scan / enrich → CSV + summary
2. Present summary grouped by issue type
3. Tyler approves a bucket
4. Agent executes; logs to CSV

---

## How To Trigger This Skill

Phrases that should activate this workflow:
- "Audit the acquisitions board"
- "Run acquisitions QC"
- "Clean up Acq Make Offer phase"
- "Find Acq records that should be sent back to LM"
- "Stamp DataFlik IDs on Acq records"
- "Fix legacy MAKE OFFER status records"
- "Reset stale Acq records"

---

## See Also

- `PIPELINE.md` — runbook with example commands per scenario
- `REFERENCE.md` — Acq UUID library and write conventions
- `Administrative/QA/Skills/lm-hygiene-audit/` — sister skill for LM board QA (shared lessons learned)
- `Administrative/QA/CLAUDE.md` — agent identity and rules
- `Acquisitions/CLAUDE.md` — Acquisitions department docs (Underwriter, Lead Manager, Acquisitions Specialist roles)

---

*Referenced by: Administrative/QA/CLAUDE.md*
