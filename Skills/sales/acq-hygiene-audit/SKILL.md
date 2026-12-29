---
name: acq-hygiene-audit
description: "Friday end-of-week Acquisitions health check. Read-only board hygiene against the DataSift default build, including whether each deal has the right offer for its phase, with every address that needs a fix listed in the reply."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 79.2% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002083667 → $0.000432901).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember
  fallback: anthropic:claude-sonnet-5-5
---

# Acquisitions hygiene

**Use it when** they ask to audit the Acquisitions board, run acquisitions QC, check whether offers were logged, or do the Friday sales health check.

**Runs:** Friday at 3:00 PM America/New_York, unattended (schedule lives in `agents/roma/agent.yaml`). Also on demand.

**Tool:** `acq_hygiene_audit`. No inputs. Read-only: it never changes a status, task, assignee, board, offer, deal, or note.

**Run by hand:** `python Skills/sales/acq-hygiene-audit/scripts/acq_hygiene.py`

## Default build it maps

The handoff from Lead Management keeps the lead temperature. Active Acquisitions cards stay Cold / Warm / Hot until Under Contract.

| Phase | Expected status | Expected task | Expected offer |
|---|---|---|---|
| Appointment / Make Offer | Cold / Warm / Hot Lead | Make Offer | none yet, or a canceled offer |
| No Contact - Make Offer | Cold / Warm / Hot Lead | No Contact Make Offer | none yet, or a canceled offer |
| Offer Follow-Up | Cold / Warm / Hot Lead | Offer Follow-Up | seller considering or sent |
| Offer Rejected | Cold / Warm / Hot Lead | Rejected Offer Follow-Up | rejected |
| Offer Accepted | Cold / Warm / Hot Lead | Send Contract | accepted |
| Under Contract | Under Contract | Process Contract | accepted or under contract, plus a deal on the record |
| Send Back to Lead Management | Cold / Warm / Hot or No Contact | Send Back to LM | any, or none |
| Referred Lead, Lost Deal | matching closed-out status | card should already be off the board | not checked |

A phase named like Pending In-Person is treated as Make Offer. Closed-out statuses (Ghosting, Not Interested, Dead Lead, Lost Deal, Closed, Fell Through) should not sit on an active phase.

Offer tracking uses the card's current offer and the property activity log (`property.offer.added` / `property.offer.updated`). Owner-level offer lists are not used: they are not tied to one property.

Also flags: no assignee, task assignee mismatch, no primary correct number, 2+ open tasks, custom tasks, overdue tasks, qualified leads with no notes, no offer logged once the card is past Make Offer, offer status that doesn't match the phase, Under Contract with no deal.

Names resolve from the live account. A renamed board or preset still matches. Unmapped names are flagged. Map extras in `config.json`.

## Reply

The report posts under your reply. One paragraph, at most 4 sentences: how many cards need a fix, the biggest pattern, and the first fix. Use addresses from the report. Stop there. Do not paste JSON, record ids, or a file. Do not add a second fix or a note that you changed nothing.

If the tool failed, one sentence: the audit didn't run, and why.

The report lists every address that needs attention, grouped by issue, in the message. Each line includes the current offer when the card was checked.

Scheduled run: at most 4 sentences, under 700 characters. Numbers exactly as they appear in the tool result.
