# REFERENCE.md — Acquisitions QA Reference

**Skill:** acq-hygiene-audit
**Last Updated:** April 28, 2026

The complete library of UUIDs, API conventions, status taxonomy, and lessons-learned for the Acquisitions board QA pipeline. Update as new things are captured.

---

## Acquisitions Board

**Board UUID:** `673ad17b-5e83-437a-98b5-60f06b0acaac`

### Column UUIDs (8 total)

| Phase | Column UUID |
|---|---|
| Underwrite | `81ce81b7-5c3b-4d86-9325-9b34f0fdba8e` |
| Appointment / Make Offer | `23bac5cf-aa96-4c86-bf1e-8907c5cc4ec0` |
| Offer Follow-Up | `a8ba31c1-6578-4c85-8970-6b8a05499be2` |
| Offer Rejected | `a1dd178b-5dab-4393-bf0c-b7505dae5b04` |
| Offer Accepted | `7908277e-f0c9-4206-a326-898b9a52c899` |
| Under Contract | `cee50edf-c4b3-43f7-ab7f-af3c284ce833` |
| Referred Lead | `d3cf4bf8-5ec8-4e67-b2bb-711886e2596f` |
| Send Back to Lead Management | `83879925-69e1-4a73-bbc4-e6c23df9fe30` |

### Cross-board references

| Board | UUID |
|---|---|
| Lead Management | `70d71cb7-b2c0-412b-887c-9d172f32c35d` |
| Acquisitions | `673ad17b-5e83-437a-98b5-60f06b0acaac` |
| Transactions | (TBD — captured when first encountered) |

---

## Task Preset UUIDs (Acquisitions)

| Preset Title | UUID | Default Assignee |
|---|---|---|
| Make Offer | `630ee06d-4584-4dc7-bcb5-944e715dd0e8` | Tim |
| Offer Follow-Up | `2b12bc3e-1a88-4948-851d-b93e8fff4029` | Tim |
| Send Back to LM | `ad5fd25d-c9ae-428c-98de-43c538eea44c` | — |
| Send Contract | `a6761a2a-44af-4e0a-8bf5-73427d55df64` | — |
| Underwrite Deal | `0f7a8715-babd-4280-9a3f-769b882cae6a` | Quentin |

---

## Status → Phase → Task Mapping (the audit's source of truth)

The Acq rule (Tyler-confirmed April 28, 2026): **status carries through from LM as the original temperature.** Cold/Warm/Hot Lead is what records have on Acq, NOT MAKE OFFER or underwrite (those are legacy patterns).

| Acq Phase | Expected Status | Expected Task | Owner |
|---|---|---|---|
| Underwrite | Cold/Warm/Hot Lead | Underwrite Deal | Quentin |
| Appointment / Make Offer | Cold/Warm/Hot Lead | Make Offer | Tim |
| Offer Follow-Up | Cold/Warm/Hot Lead | Offer Follow-Up | Tim |
| Offer Rejected | Cold/Warm/Hot Lead (transient — see send-back rule) | follow-up | — |
| Offer Accepted | Cold/Warm/Hot Lead | (TBD — likely Send Contract) | — |
| Under Contract | `under_contract` | Process Contract | Madelon |
| Referred Lead | (handoff column — TBD) | — | — |
| Send Back to Lead Management | (handoff column — sequence-driven) | — | — |

### Off-board statuses (sweep off the Acq board entirely)

| Status | Action |
|---|---|
| `listed` | Delete card, status preserved |
| `sold` | Delete card, status preserved |
| `lost_deal` | Delete card, status preserved |
| `closed` | Delete card, status preserved |
| `Dead Lead` | Delete card, status preserved |
| `Ghosting Lead` | Delete card, status preserved |
| `not_interested` | Delete card, status preserved |
| `close_out`, `follow_up` | Delete card, status preserved (or normalize) |
| `under_contract` (on non-UC column) | **Move card to Under Contract** — sequence then auto-moves to Transactions |
| `MAKE OFFER`, `underwrite` (legacy) | Convert status to Cold/Warm/Hot via prior-temp lookup |

---

## Send-Back-to-LM Time Thresholds (Tyler-approved)

| Phase | Threshold | Trigger |
|---|---|---|
| Offer Follow-Up | 30 days on column | Move to LM at AI-rule-determined temp |
| Offer Rejected | 7 days on column | Move to LM (or move to Lost Deal terminal) |
| Offer Accepted | 14 days on column | Move to LM **unless** message board shows active closing |

**Time-as-signal is a heuristic; the real signal is communication.** Cards with active recent message-board activity should not be auto-moved even if past the threshold.

---

## Routing Rule (when sending records back to LM)

Same rule as LM Needs Review (REFERENCE.md in lm-hygiene-audit):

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

## Sequence Behaviors Discovered (Acq board)

These are the side effects of card moves on the Acq board that the agent must account for:

| Card move | Sequence side effects |
|---|---|
| Move to **Appointment / Make Offer** column | Adds `Make Offer` task assigned to Tim. Does NOT clear pre-existing tasks — agent must delete legacy tasks AFTER the move. |
| Move to **Under Contract** column | Auto-moves card to Transactions board. Status becomes `under_contract` if not already. |
| Move to **Send Back to Lead Management** column | Auto-moves card to LM Needs Review column with a `Send Back to LM` task. |
| Move to a terminal column (Ghosting / Lost Deal / etc.) on LM | Auto-removes the card from the active board. Status auto-updates. |

**General rule:** card moves trigger task additions and (sometimes) status updates; status changes alone (PATCH) do NOT trigger sequences in our experience.

---

## Lessons Learned (Acq-specific)

### 1. Status carries through from LM

Acquisitions records keep their original Cold/Warm/Hot Lead status from when they were qualified by Lead Manager. Acq does NOT use a separate "in-acquisitions" status. `MAKE OFFER` and `underwrite` are legacy patterns from before this rule was set. Always normalize them.

### 2. Per-phase task ownership is fixed

- Underwrite → Quentin (he does the deal analysis)
- Make Offer / Offer Follow-Up → Tim (he handles seller-side conversation)
- Process Contract → Madelon (she handles paperwork)

If a task is assigned to a different user than the standard, check the message board before "fixing" it — there may be a real reason (e.g., Quinton temporarily took a Make Offer task to coordinate an address-mismatch resolution).

### 3. The Offer Follow-Up column is the biggest QC offender

In the April 2026 cleanup, 51% of OF records had been sitting >30 days. That column accumulates stale work because Acq doesn't have a strong "give up and send back" reflex. The send-stale-back-to-LM rule is the most important Acq QA pattern.

### 4. Off-board statuses on Acq are common

20%+ of Acq records carried `listed`, `sold`, `lost_deal`, `closed`, etc. statuses but were still sitting on active Acq columns. Sweeping these off is the first step of any cleanup — it dramatically reduces the volume to triage.

### 5. The Under Contract column is sequence-driven

Records arriving in Under Contract via card move trigger an auto-move to the Transactions board. The Acq UC column should rarely have records sitting in it; if records ARE there, something stalled in the sequence.

### 6. "Send Back to Lead Management" column is a handoff

When a card is moved here, the sequence:
1. Adds `Send Back to LM` task
2. Cross-board-moves the card to LM's Needs Review column

For QA cleanup of stale Acq records, we discovered a faster pattern than using this column: directly delete the Acq card AND create a fresh LM card in the temp-appropriate column (with the right Follow-Up task auto-assigned to Jay). This avoids landing in Needs Review and forcing another QA pass.

### 7. Search index lag

After a status update via PATCH, the records-page filter (`apply_filter` with `any_property_status`) can take up to 5–10 seconds to reflect the change. Direct `get_record(uuid)` returns the new value immediately. When verifying writes, prefer direct reads over filter queries.

---

## Active User Directory (FCRE)

For task assignment / verification:

| User | Role | UUID |
|---|---|---|
| Tyler Austin | super-admin | `afd6fcc7-d638-48fb-b938-e7edb552cd40` |
| Quentin Jivery | sensei | `497236e0-d324-4138-972c-05c791f737e5` |
| Tim Kotaniemi | marketer | `2c080eaa-e6d0-47f9-bef7-68c6d9fb4c33` |
| Jay Cabigon | marketer | `78951f5e-7819-47c7-82e4-90bc2fae4889` |
| Madelon Sibay | admin | `f67b61c5-245e-45ff-85db-8c333db69523` |

Full list lives in lm-hygiene-audit's REFERENCE.md.

---

## DataSift API Endpoints (Acq context)

All confirmed working as of April 28, 2026:

| Operation | Method | Path |
|---|---|---|
| Move card | PATCH | `/api/internal/siftline/board/column/{from_col}/card/{card_uuid}/` body `{"order":0,"column":"<to_col>"}` |
| Delete card | DELETE | `/api/internal/siftline/board/column/{from_col}/card/{card_uuid}/` |
| Create card | POST | `/api/internal/siftline/board/column/{column_uuid}/card/` body `{"prop":"<property_uuid>"}` |
| Update status | PATCH | `/api/internal/property/{uuid}/` body `{"status":"<value>"}` |
| Update DataFlik ID | PATCH | `/api/internal/property/{uuid}/` body `{"dataflik_id":"<int as string>"}` |
| Clear assignee | PATCH | `/api/internal/property/{uuid}/` body `{"assignee":null}` |

For the broader API reference (read endpoints, task management, etc.), see `lm-hygiene-audit/REFERENCE.md` and `Shared/datasift-api.md`.

---

## Scope Carve-Outs from the April 2026 Cleanup

Two records intentionally left untouched on Acq:

| Address | Phase | Why |
|---|---|---|
| 8140 61St Way N | Appointment / Make Offer | Address mismatch — Quinton actively coordinating between 8140 (seller wants to keep) and 8130 (the actual deal). Make Offer task assigned to Quinton (intentional non-standard). |
| 3145 Trout River Blvd | Offer Accepted | Past 14-day threshold but actively closing through seller's attorney (Sarah Mannion). Message board shows imminent contract signing. |

Future audits should NOT auto-fix these; check message board for resolution before flagging.

---

## Common Diagnostic Queries

```python
from crm_filters import CRMFilters
cf = CRMFilters()
ACQ = '673ad17b-5e83-437a-98b5-60f06b0acaac'

# Per-column counts
for name, col in ACQ_COLUMNS.items():
    r = cf.apply_filter({'any_boards':[ACQ], 'any_columns':[col]}, limit=1)
    print(f"{name}: {r.get('count')}")

# Account-wide MAKE OFFER survivors
r = cf.apply_filter({'any_property_status':['MAKE OFFER']}, limit=200)
print(f"MAKE OFFER total: {r.get('count')}")

# Records on Acq with off-board statuses
OFF_BOARD = ['listed','sold','lost_deal','closed','Dead Lead','Ghosting Lead','not_interested']
r = cf.apply_filter({'any_boards':[ACQ], 'any_property_status': OFF_BOARD}, limit=1)
print(f"Acq off-board status records: {r.get('count')}")
```

---

*See PIPELINE.md for the runbook. See SKILL.md for the capability map.*
