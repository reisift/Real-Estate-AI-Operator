# PIPELINE.md — Lead Manager QA Runbook

**Skill:** lm-hygiene-audit
**Last Updated:** April 28, 2026

This is the operator's guide to running Lead Manager QA. Every script defaults to dry-run; flip `--execute` only after Tyler's per-bucket approval.

All commands assume the cwd is the skill folder:
```
Administrative/QA/Skills/lm-hygiene-audit/
```

---

## Pipeline at a Glance

```
   ┌─────────────────┐
   │  audit.py       │  Scan LM board (full or per-phase) → CSV
   └────────┬────────┘
            │
   ┌────────▼─────────────────────────────────────────────┐
   │  Triage by issue type:                                │
   │   • Hygiene defects → execute.py                      │
   │   • Needs Review records → enrichment + routing path  │
   │   • Off-board orphans → orphan workflow               │
   └────────┬─────────────────────────────────────────────┘
            │
            ▼
   ┌─────────────────┐    ┌──────────────────────────┐
   │  execute.py     │ or │  Needs Review chain:     │
   │  apply fixes    │    │   lookup_prev_status.py  │
   └─────────────────┘    │   enrich_needs_review.py │
                          │   build_needs_review_    │
                          │     routing.py           │
                          │   execute_routing.py     │
                          └──────────────────────────┘
            │
            ▼
   ┌─────────────────┐
   │  stamp_dataflik │  Stamp every record missing dataflik_id
   └────────┬────────┘
            │
            ▼
   ┌─────────────────┐
   │  build_report   │  FCRE-branded PDF
   └─────────────────┘
```

---

## Scenario 0: Weekly QC summary (Monday-morning ritual)

**When:** Every Monday morning. Tyler invokes this with "run the weekly QC" or "post the weekly QC to Slack." This is the lightweight, read-only check that flags any drift that accumulated over the prior week.

```bash
# Auth is the static Sift Open API key on the fcre account (no refresh needed).
# If anything fails with 401, check: python3 ../../../Shared/clients/reisift_auth.py status

# Run the read-only scan
python3 weekly_qc_summary.py
```

The script:
- Scans LM phases (New Lead, No Contact, Nurture, Cold, Warm, Hot) for: missing tasks, duplicate tasks, wrong tasks, status/phase mismatches, off-board statuses
- Scans Acq active phases (Underwrite, Make Offer, Offer Follow-Up) for: legacy MAKE OFFER/underwrite statuses, off-board statuses, wrong tasks, wrong assignees
- Prints a Slack-ready markdown summary to stdout

**Then post it to Slack.** The agent (Claude) takes the script's stdout and posts it to the `#quality-assurance` channel (channel ID `C0B32U1AUN5`, private) via the `slack_send_message` tool. Format is already Slack-markdown.

**What the summary looks like when everything's clean:**

```
*FCRE Weekly QC Report — 2026-05-11*

✅ *Lead Management Board* — 944 active records
    All phases clean.

✅ *Acquisitions Board* — 108 records on active phases (Underwrite / Make Offer / Offer Follow-Up)
    All phases clean.

🎯 *Total defects: 0 / 1,052 records.* Pipeline is hygienic.
```

**When defects are found,** each defected phase gets a line with the category breakdown so the team can route the fix to the right QA skill (lm-hygiene-audit or acq-hygiene-audit).

**Why on-demand, not scheduled:** Tyler's decision (Aug 2026) — he runs it manually as his Monday-morning ritual so a human reads the summary before it goes to Slack. Auth is no longer a blocker (static Api-Key), but do not set this up as a scheduled task; don't re-suggest it.

---

## Scenario 1: Run a hygiene audit (full board)

**When:** Periodic check; before/after a big cleanup; ad-hoc spot check.

```bash
# Run scanner against the entire LM board.
python3 audit.py --no-throttle
# → Resources/audits/lm-hygiene-YYYY-MM-DD.csv

# Or per-phase (faster for individual cleanups):
python3 audit.py --phase cold --tag cold --no-throttle
python3 audit.py --phase warm --tag warm --no-throttle
python3 audit.py --phase "needs review" --tag needs-review --no-throttle
python3 audit.py --phase "new lead" --tag new-lead --no-throttle
```

**Output summary** breaks down by `issue_type` and bucket. Look at the CSV for per-record detail.

---

## Scenario 2: Apply hygiene fixes from an audit CSV

**When:** Audit found defects, Tyler approved a bucket of fixes.

```bash
# Dry-run first — prints every API call that would fire
python3 execute.py --csv lm-hygiene-2026-04-28-cold.csv

# Tyler approves → execute live
python3 execute.py --csv lm-hygiene-2026-04-28-cold.csv --execute
```

**What it handles automatically:**
- `terminal-on-active` → moves card to matching terminal column (Tyler's sequences then auto-update status and remove card)
- `off-board-status` (sold/listed) → moves card to Lost Deal column
- `unknown-status` (close_out/follow_up) → deletes tasks + removes card from board
- `mismatch` and `wrong-task` (per-row hand-coded patterns)

**Always restart any wrong-task record by DELETE, not COMPLETE.** Sequences respawn completed tasks. (Why this matters → REFERENCE.md "Sequence-loop trap.")

---

## Scenario 3: Triage Needs Review (the multi-step flow)

**When:** Needs Review column has records — typically from Acquisitions sending leads back.

```bash
# 3a) Audit Needs Review specifically.
python3 audit.py --phase "needs review" --tag needs-review --no-throttle
# → lm-hygiene-2026-04-28-needs-review.csv

# 3b) For each MAKE OFFER record, walk activity log for prior temperature.
python3 lookup_prev_status.py
# → /tmp/make_offer_prev.json   (resumable cache)

# 3c) Enrich with SiftMap AI scores + equity + distressors. Writes scores back to CRM.
python3 enrich_needs_review.py
# → /tmp/needs_review_enrich.json   +   lm-hygiene-2026-04-28-needs-review-enriched.csv

# 3d) Apply the Cold/Warm/Hot routing rule.
python3 build_needs_review_routing.py
# → lm-hygiene-2026-04-28-needs-review-routing.csv

# 3e) Tyler reviews routing distribution. Approves. Then:
python3 execute_routing.py --csv lm-hygiene-2026-04-28-needs-review-routing.csv --execute
```

### The routing rule (Tyler-approved April 28, 2026)

```
Hot bar (uniform):  AI ≥ 90  AND  REAL distressor  AND  equity ≥ 50%

Else:
  prior Hot/Warm + AI ≥ 40 (or unknown) → Warm  (downgrade preserve)
  AI ≥ 80                                → Warm
  AI ≥ 60 with any distressor           → Warm
  Otherwise                              → Cold

Real distressors: probate, lis pendens, vacant property, recent delinquent,
  pre probate, divorce, court order, final judgment, other lien, bad credit
Soft signals (NOT real): senior homeowners, low income
```

If the rule changes, edit `temperature_for()` in `build_needs_review_routing.py`.

---

## Scenario 4: Off-board orphan sweep

**When:** SiftMap or other reports surface more records than the LM board shows. Possible cause: records have an active LM status but aren't on the board.

```bash
# 4a) Find them. Pulls every active-status record account-wide and
#     checks if each has a card on the LM board.
#     (No dedicated script yet — adapt the snippet below or run inline.)

python3 -c "
from concurrent.futures import ThreadPoolExecutor, as_completed
from crm_api import CRMClient
from crm_filters import CRMFilters
from throttle import Throttle
crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf = CRMFilters()
LM = '70d71cb7-b2c0-412b-887c-9d172f32c35d'

active = []
offset = 0
total = None
while True:
    r = cf.apply_filter({'any_property_status':['new_lead','No Contact New Lead','Cold Lead','Warm Lead','Hot Lead']}, limit=200, offset=offset)
    rows = r.get('results') or []
    active.extend(rows)
    if total is None: total = r.get('count') or len(rows)
    if len(active) >= total or not rows: break
    offset += 200

orphans = []
def fetch(rec): return rec, crm.get_cards(rec['uuid'])
with ThreadPoolExecutor(max_workers=32) as pool:
    for fut in as_completed([pool.submit(fetch, r) for r in active]):
        rec, cards = fut.result()
        if not any((c.get('board') or {}).get('uuid') == LM for c in cards):
            orphans.append((rec, cards))
print(f'Orphans: {len(orphans)}')
"
```

### Three categories of orphan and the fix per category

| Category | Fix |
|---|---|
| On Acquisitions board (in flight, status not yet updated) | Leave alone — Acquisitions QC handles |
| On terminal column (Fell Through etc.) with stale active status | `update_status` → `lost_deal` (sequence cleans up) |
| No card at all (truly invisible) | `create_card` to LM column matching status, then **delete any existing tasks and create the standard preset task** |

Important: when adding a card to a phase, ALWAYS clean up tasks too. Stale custom tasks left in place are the most common QC defect after orphan recovery. (See REFERENCE.md "Card creation discipline.")

---

## Scenario 5: Stamp DataFlik IDs on every LM record

**When:** Preparing to bulk-enrich AI scores via the SiftMap UI. Every record on the board needs its `dataflik_id` set so SiftMap can find and update it.

```bash
# Dry-run to see how many records would be touched
python3 stamp_dataflik.py

# Live run — resumable across multiple calls
python3 stamp_dataflik.py --execute
# → /tmp/stamp_dataflik_progress.json   (resumable progress cache)
```

**What happens:**
- For each record without a `dataflik_id`: SiftMap autocomplete by address → pick best match → PATCH `dataflik_id` onto the CRM record. (Tag write is unreliable — see REFERENCE.md "Tag write gotcha".)
- Records that already have a `dataflik_id` are skipped.

After stamping completes, Tyler runs the SiftMap UI bulk filter + download to populate AI scores on all records.

---

## Scenario 6: Build the FCRE-branded PDF report

**When:** End-of-campaign documentation; sharing results with the team.

```bash
python3 build_report_pdf.py
# → Resources/audits/LM-Hygiene-Cleanup-Report-YYYY-MM-DD.pdf
```

Edit the `build()` function in `build_report_pdf.py` to update content, KPIs, or add new sections. Brand palette is defined at the top of the file (NAVY/SLATE/ORANGE/GREEN/RED/YELLOW).

---

## Resumability

Long runs (Cold scan, AI score enrichment, DataFlik stamping) write progress files to `/tmp/`:

| Process | Cache file |
|---|---|
| Activity-log prior-temp lookup | `/tmp/make_offer_prev.json` |
| SiftMap enrichment | `/tmp/needs_review_enrich.json` |
| DataFlik ID stamping | `/tmp/stamp_dataflik_progress.json` |
| Orphan list (interim) | `/tmp/lm_orphans.json` |

Re-running picks up from where it left off. To force a full re-run, delete the cache file first.

---

## Workspace timeouts

The bash sandbox times out at 45 seconds per call. To stay under that:

- Use `--no-throttle` on `audit.py` and `enrich_needs_review.py` (they're read-only)
- Bump worker count in long jobs (audit uses 24 workers by default; tune up to 32 if needed)
- For very large batches (700+ records), run in two passes — the cache files survive across calls

---

## When in doubt, dry-run

Every executor accepts `--execute` to commit. Without it, the script prints every API call it would fire. Always dry-run first on a fresh CSV.

---

*See SKILL.md for capability map. See REFERENCE.md for UUIDs and write conventions.*
