---
type: map
---
# DataSift account → what to call

Shared skill: **`datasift-account`** (tool `datasift_account`). Every employee can **read** anything in the operator's account. Say the **business thing** you are checking (activity log, Hot column, SiftMap count) — never the skill name.

Writes that change the account are previewed first (`commit` only after they say yes). Heavy spends (skip trace, map-detail, add-from-map) stay careful. Day-to-day probing is free and should just run.

Titles work wherever an id does (`"HOT Leads (Qualified)"`, `"Probate"`). If two match, the tool lists them — ask which.

## Operator language → action

| They say / mean | Action | Notes |
|---|---|---|
| Activity log / what changed / when did it move / history on this property | `record-log` | Address or uuid. This is the property Activity Log. |
| Message board / notes on the record | `record-notes` | Team notes on the property. |
| Open the record / what's on file / pull up 123 Main | `record` or `find-record` | Full record vs search hits. |
| Custom fields on a property | `record-fields` | |
| Which board / column is this on | `record-cards` | |
| Tasks on this property | `record-tasks` | |
| Documents / files on the record | `record-documents` | |
| What's in a named column or phase | `column-cards` with their words | Same call for cold, new leads, warm, hot, nurture. Do not call `siftline` first. If several columns match, the tool lists them — ask which. |
| When did this card enter a column | `card-history` | Needs column + card. |
| How many records match X / list counts | `record-count`, `lists`, `preset-count` | Prefer a saved preset when they name one. |
| Absentee owners / free & clear / senior / owner-occupied **in the account** | Prefer `system-lists` (has the count on each row). Or `record-count` / `records` with `{"any_lists": ["Absentee Owners"]}` | Titles work. Never invent `absentee: true`. |
| Breakdown by zip (of a list) | `records` with that `any_lists` filter (paginate) | Group from the address zip. Count first via `system-lists` or `record-count`. |
| What's in a saved filter / preset | `filter-preset`, `preset-records` | |
| Tags / phone tags | `tags`, `phone-tags` | |
| Statuses | `statuses` | |
| Tasks across the account | `tasks` | |
| Owner / phones / is this still the owner | `owner`, `owner-current` | |
| Deals | `deals` | |
| Account activity (imports, exports, bulk jobs) | `activity` | **Not** the property activity log. |
| Usage / credits / why is usage high | `usage`, `usage-history` | |
| Calls logged that day | `calls` | |
| **SiftMap** — how many in a zip/county, absentee, senior, sold flips | `map-search` | Shortcuts below. Which More Filters section and which plan: [[datasift/features/siftmap/index]]. `limit: 1`, answer `total`. Free. Do **not** open `map-detail` to count. |
| Saved SiftMap filter / what it matches now | `map-filters` → `map-filter-search` | |
| Look up one address on the map (basic facts) | `map-find` | Free basics. |
| Full SiftMap property dossier | `map-detail` | Costs usage unless already owned / fetched this period. Ask first. |
| Add map hits into the account | `add-from-map` | Costs usage. Preview + confirm. |
| Post on the message board | `add-note` | Write — preview, then `commit`. |
| Move / add SiftLine card | `add-card`, `move-card` | Write — preview, then `commit`. Prefer a playbook/skill when this is a repeatable workflow. |
| Something with no named action | `api-search` then `api-call` | |

## SiftMap shortcuts

Which section and which plan: [[datasift/features/siftmap/index]]. These words go on the `map-search` query. The tool rewrites them, then drops them so a leftover word cannot widen the search.

| You say | Send |
|---|---|
| This zip / this county | `"zip": "32548"` or `"county": "Okaloosa", "state": "FL"` |
| Absentee | `"absentee": true` → owner does not live there |
| Senior (Pro distressor) | `"senior": true` |
| Flips in the last 6 months | `"flip": true` and `"sold_within_months": 6` |
| Single-family, condo, land, … | `"property_type": "single family"` |

`limit: 1`, answer `total`. Account absentee (the Absentee Owners list) is a different number. Say “in your account” or “on SiftMap.”

## Rules of the road

1. **Read first, talk in outcomes.** "Checking the activity log on 110 Hawkins" — not "running datasift account."
2. **Answer the question.** If they asked when it hit Hot, say the date. Do not dump JSON or say the skill finished.
3. **SiftMap counts** use `map-search` (or a saved filter). Atlas and anyone else with this skill can answer market-size questions this way.
4. **Property activity log ≠ account Activity page.** Log on a record → `record-log`. Imports/exports list → `activity`.
5. **Writes** need a clear yes (and `confirm_code` when the tool asks). Reads do not.
6. Deeper product explainers live under [[datasift/features/index]] — open with `brain_read` when they ask how a screen works. This page is for **calling the tool**.

Docs: https://developers.datasift.ai/ · Skill runbook: installed `datasift-account` SKILL.md
