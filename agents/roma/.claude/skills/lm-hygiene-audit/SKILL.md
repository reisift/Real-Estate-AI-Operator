---
name: lm-hygiene-audit
description: "Friday end-of-week Lead Management health check. Read-only board hygiene against the DataSift default build, with every address that needs a fix listed in the reply."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 82.1% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.001745667 → $0.000312854).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember
  fallback: anthropic:claude-sonnet-5-5
---

# Lead Management hygiene

**Use it when** they ask to audit the Lead Management board, run LM hygiene, or do the Friday sales health check. Morning counts and yesterday's follow-up are `lead-management-kpi-qa`.

**Runs:** Friday at 3:00 PM America/New_York, unattended (schedule lives in `agents/roma/agent.yaml`). Also on demand.

**Tool:** `lm_hygiene_audit`. No inputs. Read-only: it never changes a status, task, assignee, board, or note.

**Run by hand:** `python Skills/sales/lm-hygiene-audit/scripts/lm_hygiene.py`

## Default build it maps

Names resolve from the live account. `config.json` only holds board titles and optional overrides.

| Phase | Expected status | Expected task |
|---|---|---|
| New Lead | New Lead | Call New Lead |
| No Contact New Lead | No Contact New Lead | No Contact New Lead |
| Nurture New Lead | No Contact New Lead | Nurture New Lead |
| COLD / WARM / HOT | Cold / Warm / Hot Lead | COLD / WARM / HOT Follow-Up |
| Needs Review | No Contact or Cold/Warm/Hot | Send Back to LM |
| Send to Acquisitions | Cold / Warm / Hot Lead | none required (handoff keeps temperature) |
| Lost Deal, Ghosting, Not Interested, Dead Lead | matching closed-out status | card should already be off the board |

Also flags: lead status on no board, cards on Lead Management and Acquisitions at once, no assignee, task assignee mismatch, no primary correct number, 2+ open tasks, custom tasks, overdue tasks, qualified leads with no notes.

A renamed board or preset still matches. Anything the defaults don't catch is **unmapped**, never silently dropped. Map it in `config.json` (`status_roles`, `phase_roles`, `task_roles`).

## Reply

The report posts under your reply. One paragraph, at most 4 sentences: how many cards need a fix, the biggest pattern, and the first fix. Use addresses from the report. Stop there. Do not paste JSON, record ids, or a file. Do not add a second fix or a note that you changed nothing.

If the tool failed, one sentence: the audit didn't run, and why.

The report lists every address that needs attention, grouped by issue, in the message.

Scheduled run: at most 4 sentences, under 700 characters. Numbers exactly as they appear in the tool result.
