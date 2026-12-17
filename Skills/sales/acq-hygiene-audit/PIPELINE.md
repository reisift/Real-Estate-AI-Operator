# PIPELINE.md — Acquisitions QA Runbook

**Skill:** acq-hygiene-audit
**Last Updated:** April 28, 2026

This is the operator's guide for running QA on the Acquisitions SiftLine board. Every script defaults to dry-run; flip `--execute` only after Tyler's per-bucket approval.

All commands assume the cwd is the skill folder:
```
Administrative/QA/Skills/acq-hygiene-audit/
```

For shared scripts (DataFlik stamping, PDF report), use the `lm-hygiene-audit/` folder instead.

---

## Pipeline at a Glance

```
   ┌──────────────────────┐
   │  STEP 1: Off-board   │  Sweep listed/sold/lost/Dead/Ghosting off
   │  status sweep        │  the Acq board.  Status preserved, tasks
   │  acq_offboard_       │  cleared, cards deleted (under_contract →
   │  cleanup.py          │  moves to Under Contract → Transactions).
   └──────────┬───────────┘
              │
   ┌──────────▼───────────┐
   │  STEP 2: DataFlik    │  Stamp dataflik_id on every remaining
   │  ID stamping         │  record so Tyler can bulk-enrich AI
   │  ../lm-hygiene-audit/│  scores via SiftMap UI.
   │  stamp_dataflik.py   │
   │  --board acq         │
   └──────────┬───────────┘
              │
   ┌──────────▼───────────┐
   │  STEP 3: Per-phase   │  Walk one column at a time. For each:
   │  hygiene             │   – fix legacy MAKE OFFER → Cold/Warm/Hot
   │  (manual / inline    │   – ensure phase-correct task & assignee
   │   scripts)           │   – move/route as needed
   └──────────┬───────────┘
              │
   ┌──────────▼───────────┐
   │  STEP 4: Stale       │  Records past per-phase threshold get
   │  record routing      │  routed back to LM at AI-rule temp.
   │  acq_offer_followup_ │  Currently scoped to Offer Follow-Up;
   │  cleanup.py          │  pattern reusable for Rejected/Accepted.
   └──────────┬───────────┘
              │
   ┌──────────▼───────────┐
   │  STEP 5: Account-    │  Find records anywhere with legacy
   │  wide legacy status  │  MAKE OFFER / underwrite status, reset
   │  sweep               │  to Ghosting Lead, clear tasks, clear
   │  (inline)            │  assignee.
   └──────────────────────┘
```

---

## Scenario 1: First-pass off-board status sweep

**When:** Before any phase-by-phase cleanup. Removes records that shouldn't be on Acq at all.

```bash
# Dry-run — see what would happen
python3 acq_offboard_cleanup.py

# Execute
python3 acq_offboard_cleanup.py --execute
```

**What it handles automatically:**
- `listed`, `sold`, `lost_deal`, `closed`, `Dead Lead`, `Ghosting Lead`, `not_interested`, `close_out`, `follow_up` → delete tasks + delete card from Acq
- `under_contract` → move card to Under Contract column (sequence then sends to Transactions)
- Status itself is NOT changed (we preserve why-the-deal-was-lost)

---

## Scenario 2: DataFlik ID stamping (Acq board)

**When:** After Step 1, before Tyler runs his SiftMap UI bulk filter+download for AI score enrichment.

```bash
# From the LM skill folder (it's the shared script)
cd ../lm-hygiene-audit/
python3 stamp_dataflik.py --board acq             # dry run
python3 stamp_dataflik.py --board acq --execute   # live
```

Resumable cache: `/tmp/stamp_dataflik_acq_progress.json`.

After completion, Tyler runs his SiftMap UI bulk filter+download to populate AI scores via the SiftMap → CRM sync.

---

## Scenario 3: Per-phase hygiene walkthrough

For each phase (Underwrite → Appointment / Make Offer → Offer Follow-Up → Offer Rejected → Offer Accepted), bring Tyler the full record list and decide actions per record. Pattern from the April 2026 cleanup:

### Underwrite (small column — ~5–10 records)
For each record:
- If status MAKE OFFER → activity-log prior-temp lookup, default Cold; update status
- If task is Make Offer (Tim) and the message board shows underwriting was done → MOVE card to Appointment / Make Offer column (sequence handles task swap)
- Otherwise ensure 1 Underwrite Deal task assigned to Quentin

### Appointment / Make Offer (typically the biggest column)
For each record:
- If status is MAKE OFFER → activity-log prior-temp → set Cold/Warm/Hot
- Ensure exactly 1 `Make Offer` task assigned to Tim — delete others, create via preset if missing
- Watch for assignee overrides: a non-Tim Make Offer task may be intentional (e.g., Quentin coordinating an address mismatch). Check the message board before changing.

### Offer Follow-Up (also large; the most send-back-to-LM action)
See **Scenario 4** — has its own dedicated executor.

### Offer Rejected, Offer Accepted (small columns — review per record)
- Pull each record's status, task, days-on-column, message board
- Per Tyler:
  - Offer Rejected: ~7-day follow-up window; past that → send back to LM
  - Offer Accepted: ~14-day window; past that → send back UNLESS active closing in message board
- Apply send-to-LM pattern (see Scenario 4 logic) for stale ones; clean status/task in place for fresh ones

---

## Scenario 4: The Offer Follow-Up cleanup (the big one)

**When:** OF column has 50+ records and you need the bulk pattern.

```bash
# Step 1: Plan (this is implicit in the executor; the full plan
# JSON gets written by an inline planner script — see source for details).
# Output: /tmp/acq_of_full_plan.json

# Step 2: Dry-run
python3 acq_offer_followup_cleanup.py

# Step 3: Execute
python3 acq_offer_followup_cleanup.py --execute
```

**What it does per record:**

| Days on OF | Action |
|---|---|
| ≤30 days | Keep on Acq. If status is legacy MAKE OFFER, set Cold/Warm/Hot per AI rule. Ensure 1 `Offer Follow-Up` task by Tim. |
| >30 days | Move to LM at AI-rule-determined temp (Hot/Warm/Cold). Delete all tasks → update status → delete Acq card → create LM card → confirm matching Follow-Up task assigned to Jay. |
| Unknown age | Reset to fresh: status `Cold Lead`, delete tasks, move card from OF to Appointment / Make Offer column (sequence adds Make Offer task by Tim). |

**The AI routing rule (same as LM Needs Review):**

```
Hot bar:  AI ≥ 90  AND  real distressor  AND  equity ≥ 50%
Warm:     AI ≥ 80,  OR  AI ≥ 60 with any distressor,  OR
          prior Hot/Warm with AI ≥ 40
Cold:     Everything else

Real distressors: probate, lis pendens, vacant property, recent delinquent,
  pre probate, divorce, court order, final judgment, other lien, bad credit
Soft signals (NOT real): senior homeowners, low income
```

---

## Scenario 5: Account-wide legacy status sweep

**When:** Looking for records sitting in limbo with stale `MAKE OFFER` or `underwrite` status that aren't on any active board.

Inline script (no dedicated file yet):

```python
from crm_api import CRMClient
from crm_filters import CRMFilters
crm = CRMClient(); cf = CRMFilters()

# Pull records account-wide with legacy statuses
for status in ['MAKE OFFER', 'underwrite']:
    rows = []  # paginate via cf.apply_filter({'any_property_status':[status]})
    for rec in rows:
        cards = crm.get_cards(rec['uuid'])
        # Truly orphan = no card on any board
        if not cards:
            # delete tasks; status → Ghosting Lead; clear assignee
            for t in crm.get_tasks(rec['uuid'], completed=False):
                crm.delete_task(t['uuid'], dry_run=False)
            crm.update_status(rec['uuid'], 'Ghosting Lead', dry_run=False)
            crm.assign(rec['uuid'], None, dry_run=False)
```

Verify with `cf.apply_filter({'any_property_status':['MAKE OFFER']})`. Search index has a small lag (~5s) before reflecting status changes.

---

## Resumability

Long-running operations write progress files:

| Process | Cache file |
|---|---|
| Acq DataFlik stamping | `/tmp/stamp_dataflik_acq_progress.json` |
| OF cleanup full plan | `/tmp/acq_of_full_plan.json` |

Re-running picks up from where it left off. Delete cache files to force fresh runs.

---

## When in doubt, dry-run

Every executor accepts `--execute` to commit. Without it, the script prints every API call it would fire. Always dry-run first.

---

*See SKILL.md for capability map. See REFERENCE.md for Acq UUIDs and conventions.*
