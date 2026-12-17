# REFERENCE.md — Lead Manager QA Reference

**Skill:** lm-hygiene-audit
**Last Updated:** April 28, 2026

The complete library of UUIDs, API conventions, and lessons-learned discovered during the April 2026 cleanup campaign. Update as new things are captured.

---

## Lead Management Board

**Board UUID:** `70d71cb7-b2c0-412b-887c-9d172f32c35d`

### Column UUIDs (13 total)

| Phase | Column UUID |
|---|---|
| New Lead (Unqualified) | `3e25a2cd-b5e9-49c6-b242-640ad29630b4` |
| No Contact New Lead (Unqualified) | `5e74b242-43b9-4d85-a7bf-bf37f7fea36d` |
| Nurture New Lead (Unqualified) | `1f7a9f1e-d8bf-4863-badb-e8faf26f2457` |
| COLD Leads (Qualified) | `00e807ec-348b-410c-923d-d1244a5c9cc2` |
| WARM Leads (Qualified) | `8f3374d8-93c5-487d-8dfa-8acea7fb43c7` |
| HOT Leads (Qualified) | `1a7d1fda-0fda-4fa0-aa4e-ecb17d1ba915` |
| Send to Acquisitions | `3c6bee10-00e2-42e3-95a1-a54af71c6fb2` |
| Needs Review | `34656a91-190e-48cd-8ccf-368244000923` |
| Became Buyer | `0a560ba4-fc3d-42be-8fb2-468df5b9c368` |
| Ghosting Lead | `2d886e82-0ce8-4cc3-8abc-cffc04fc452a` |
| Not Interested Anymore | `5ec76739-4412-4963-be49-9ba92102848f` |
| Dead Lead | `aced3bdc-aeab-44e6-8701-c88b0e6a2690` |
| Lost Deal | `a87093ba-8a7a-4afa-9f90-0e281436789a` |

### Other boards (for cross-board context)

| Board | UUID |
|---|---|
| Acquisitions | `673ad17b-5e83-437a-98b5-60f06b0acaac` |

---

## Task Preset UUIDs

Lead Management presets (the ones the audit creates):

| Preset Title | UUID |
|---|---|
| Call New Lead | `44be0968-a2a8-4982-8943-d046a5410378` |
| No Contact New Lead | `8ebbd085-a223-48bc-9eba-af2bf533fe11` |
| Nurture New Lead | `94789d91-3a6e-458f-943f-b83f3d088036` |
| COLD Follow-Up | `ca4b3e92-0277-4324-bd87-1a62bd466939` |
| WARM Follow-Up | `1624c35e-d2ed-43f3-a2ee-8eec8621eecf` |
| HOT Follow-Up | `c3473bb2-d6fc-4b89-99d4-758f2a4243e2` |
| Ghosting Lead Follow-Up | `21db0d57-b5eb-4d3e-828c-f4f61ae98615` |

Acquisitions presets (for cross-reference):

| Preset Title | UUID |
|---|---|
| Make Offer | `630ee06d-4584-4dc7-bcb5-944e715dd0e8` |
| Offer Follow-Up | `2b12bc3e-1a88-4948-851d-b93e8fff4029` |
| Send Back to LM | `ad5fd25d-c9ae-428c-98de-43c538eea44c` |
| Send Contract | `a6761a2a-44af-4e0a-8bf5-73427d55df64` |
| Underwrite Deal | `0f7a8715-babd-4280-9a3f-769b882cae6a` |

To re-fetch live: `crm.list_task_presets()`.

---

## Active Status Taxonomy (FCRE Account)

System-default (snake_case): `new_lead`, `under_contract`, `closed`, `sold`, `listed`, `not_interested`, `follow_up`, `close_out`, `lost_deal`, `underwrite`, `lead`

User-created (Title Case, mostly Quentin): `No Contact New Lead`, `Cold Lead`, `Warm Lead`, `Hot Lead`, `Dead Lead`, `Ghosting Lead`, `Long Term Follow up`, `MAKE OFFER`, `Deep Prospect`, `Updated`, `Exhausted`, `Skip Again`

Inactive / legacy (do NOT write): `buyer`, `buyer_found`, `buyer_lost`, `dnc`, `opt_out`, `prospecting`, `push_deal`, `refer_lead`, `transactions`

---

## DataSift API Write Endpoints — Confirmed Working

| Operation | Method | Path | Body |
|---|---|---|---|
| Update status | PATCH | `/api/internal/property/{uuid}/` | `{"status": "<value>"}` |
| Update DataFlik ID | PATCH | `/api/internal/property/{uuid}/` | `{"dataflik_id": "<int as string>"}` |
| Move card | PATCH | `/api/internal/siftline/board/column/{from_col}/card/{card_uuid}/` | `{"order": 0, "column": "<to_col>"}` |
| Delete card | DELETE | `/api/internal/siftline/board/column/{from_col}/card/{card_uuid}/` | (none) |
| **Create card** | POST | `/api/internal/siftline/board/column/{column_uuid}/card/` | `{"prop": "<property_uuid>"}`  ← field is `prop`, NOT `property` |
| Create task | POST | `/api/internal/task/create-by-preset/` | `{"timezone":"...", "end_of_day":"...", "task_preset":"<uuid>", "assigned_to_property":"<uuid>"}` |
| Complete task | POST | `/api/internal/task/{task_uuid}/complete/` | (none) |
| Delete task | DELETE | `/api/internal/task/{task_uuid}/` | (none) |
| Create tag | POST | `/api/internal/tag/` | `{"title": "<string>"}` |

---

## DataSift API Read Endpoints

| Operation | Method | Path |
|---|---|---|
| List records (filter DSL) | POST | `/api/internal/property/` (with `x-http-method-override: GET`) |
| Property detail | GET | `/api/internal/property/{uuid}/` |
| List cards on a property | GET | `/api/internal/siftline/property/{uuid}/card/` |
| List columns on a board | GET | `/api/internal/siftline/board/{board_id}/column/` |
| List task presets | GET | `/api/internal/task-group/{group_uuid}/task-preset/` |
| List tasks | GET | `/api/internal/task/?property={uuid}&completed=0` |
| Activity log | GET | `/api/internal/property/{uuid}/logs/` |
| Tags account-wide | GET | `/api/internal/tag/` |

---

## Lessons Learned (the hard-won truths)

### 1. Sequence-loop trap

**Marking a follow-up task `complete` triggers the SiftLine sequence loop, which immediately respawns a new task of the same type.** That's by design for normal workflow ("I called today, schedule the next call"). For QA cleanup where the intent is "this task should never have been here," ALWAYS use `delete_task`. Reserve `complete_task` for genuine work-completion only.

### 2. Card creation discipline

When `create_card` adds a property to a board column, **stale tasks on the property record do not get cleaned up automatically.** Always pair `create_card` with a task pass: delete any existing open tasks that don't match the phase, then create the standard preset task. Otherwise the record ends up with multiple tasks, and the next audit will flag it as `duplicate-tasks` or `wrong-task`.

### 3. Sequence-driven side effects

Tyler's SiftLine sequences fire on card moves AND status changes. They handle:
- **Status auto-update:** moving a card to Lost Deal flips status to `lost_deal`. Same for `listed`/`sold` → `lost_deal`.
- **Card removal:** moving a card to a terminal column (Lost Deal, Ghosting, Not Interested, Dead Lead) automatically removes it from the active board.
- **Task clearing:** moves to terminal columns clear pending tasks. **Moves to active Acq columns (Appointment / Make Offer, Offer Follow-Up) DO add the new task but do NOT clear legacy tasks** — agent must delete legacy tasks AFTER the move. Confirmed on Acq board April 28, 2026.

The agent should NOT manually update status when moving to a terminal — the sequence handles it. Doing both can cause double-fire issues.

### 4. AI score writeback is silent-fail

PATCH `/property/{uuid}/` with `{"investor_score": ...}` returns 200 OK but does NOT persist the value. The endpoint silently strips AI score fields. The few records that show AI scores got them via a different mechanism (likely SiftMap "Save to CRM" sync).

**Workaround discovered:** stamp `dataflik_id` on every record (which IS writeable), then run SiftMap's UI bulk filter + download to populate AI scores via the sync mechanism.

### 5. Tag writeback is undocumented

PATCH `/property/{uuid}/` with `{"tags_add": ["title"]}` or `{"tags_add": ["uuid"]}` silently fails. Sub-resource POSTs (`/property/{uuid}/tag/`) return 404. The correct write path for tags is unknown — capture a fresh DevTools trace from the UI when adding a tag manually to discover the right endpoint.

Tag CREATE works fine: `POST /api/internal/tag/` with `{"title": "..."}` returns the new tag UUID.

### 6. dataflik_id type variance

The CRM stores `dataflik_id` as `int` when imported from native ingestion, and as `str` when written via PATCH. SiftMap returns it as `int`. When matching across sources, always normalize to `str(df)` before comparing.

### 7. Activity log status events

`property.status.updated` events have payload shape `{"property": {"status": ["from", "to"]}}` — both lowercased. To find prior temperature on a MAKE OFFER record, walk events newest-first and pick the most recent transition where the destination matches a real lead temperature. Skip transitions where destination is `make offer`, `underwrite`, or `follow_up` (transient Acquisitions states).

### 8. `count`, not `total`

Records-page filter responses include `count` (and sometimes also `total`). Always check `count` first when paginating.

### 9. Pagination loop bug pattern

A common bug: pagination loops that use `total = r.get('total') or len(all_rows)` will exit on the first page because `total` is missing and len matches the first page. Always use the actual response key (`count`).

### 10. Workspace timeout

The bash sandbox has a 45-second hard timeout. For long-running operations:
- Use `--no-throttle` on read-only paths (audit, enrichment)
- Bump parallelism (16 → 24 → 32 workers if API tolerates)
- Write resumable progress to `/tmp/` so partial work survives

### 11. Status string casing

Property statuses must be written using the EXACT casing returned from `/api/internal/properties/status/`. System-default statuses are snake_case (`new_lead`, `lost_deal`); user-created statuses are whatever casing the creator typed (`Cold Lead`, `MAKE OFFER`). Never normalize on write.

### 12. Card-move endpoint requires source column

Moving a card requires BOTH the source column UUID (in the URL) AND the destination column UUID (in the body). The agent must know where the card is currently sitting before issuing a move. Pull that from `get_cards(property_uuid)` if not already known.

---

## Slack Channels

| Channel | ID | Purpose |
|---|---|---|
| `#quality-assurance` | `C0B32U1AUN5` | Private. Weekly QC summary posts here every Monday. |

---

## FCRE Brand Palette (for reports)

```
Primary navy:    #1a2332
Slate secondary: #2c3e50
Accent orange:   #e67e22
Success green:   #27ae60
Alert red:       #e74c3c
Warning yellow:  #f39c12
Light bg:        #f0f2f5
Mid gray:        #7f8c8d
Light gray:      #e8eaed
Body text:       #222b35
```

Used in `build_report_pdf.py`. Sourced from existing FCRE underwriting reports.

---

## DataSift Routing-Rule Constants (Tyler-approved April 28, 2026)

### Real distressors (count toward Hot bar)
```python
REAL_DISTRESSORS = {
    "probate properties", "pre probate", "lpendens", "vacant property",
    "recent deliquent", "other lien", "bad credit", "divorce property",
    "court order", "final judgment",
}
```

### Soft signals (do NOT count)
```python
SOFT_SIGNALS = {"senior homeowners", "low income"}
```

### Hot routing thresholds
```
Hot:   AI ≥ 90  AND  any real distressor  AND  equity ≥ 50%
Warm:  AI ≥ 80  OR  (AI ≥ 60 AND any distressor)  OR  prior temp Hot/Warm with AI ≥ 40
Cold:  Everything else
```

---

## Useful Helper Scripts

For ad-hoc queries (run these from `Shared/clients/`):

```python
# Count records per LM column
from crm_filters import CRMFilters
cf = CRMFilters()
LM = '70d71cb7-b2c0-412b-887c-9d172f32c35d'
for name, uuid in COLUMNS.items():
    r = cf.apply_filter({'any_boards':[LM], 'any_columns':[uuid]}, limit=1)
    print(f"{name}: {r.get('count')}")

# Find orphans (active status, off LM board)
# (See PIPELINE.md "Scenario 4")

# Resolve dataflik_id for a single address
from siftmap_api import SiftMapClient
sm = SiftMapClient()
hits = sm.autocomplete("123 Main St Tampa FL")
```

---

*See PIPELINE.md for the runbook. See SKILL.md for the capability map.*
