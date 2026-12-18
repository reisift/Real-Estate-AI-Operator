---
type: feature
see_when:
  - open api
  - api key
  - webhook
  - webhooks
  - developer
  - mcp
---
# Open API and webhooks

Map: [[datasift/features/index]]

The Open API lets software read and change your DataSift account. It's how all five employees see your records. **Webhooks** go the other way: DataSift tells another tool when something happens.

- Make a key in Settings > Integrations > Open API. Name it for what will use it.
- A key is a password. Keep it in `.env`, never in chat, and replace it if it gets out.
- CRM reads and SiftMap searches are free. Opening a SiftMap detail can consume property usage. See [[datasift/features/credits-and-usage/index]].
- Developer docs: https://developers.datasift.ai

## Start small
Ask for a number you can check, such as how many records are in the account. Shared access is for reads and previews. A write requires an installed skill authorized for that specific action.

## For the AI team
The client is `clients/datasift_account.py`, tool `datasift_account`, key `DATASIFT_API_KEY` as `Authorization: Api-Key`. CRM base `https://apiv2.reisift.io`. SiftMap base `https://map.reisift.io`. Catalog: `clients/datasift_catalog.json`. Portal: https://developers.datasift.ai

1. Work back from the requested result. With `plan_reads`, name the required sources, operations and completion criteria. Consult the feature pages, `datasift_reference`, account `help` and `api-search` as needed. A catalog entry is not live data.
2. Choose the next authorized read from the result. `read_dataset` collects every page of one free source:
   - Account: `records` (a records-page filter), `preset-records`, `board`, `column-cards`, `tasks`, `deals`, `usage-history`.
   - Catalogs: `lists`, `system-lists`, `tags`, `phone-tags`, `filter-presets`, `custom-fields`.
   - SiftMap: `siftmap` (the same query as `map-search`) and `siftmap-filter` (a saved filter). Free basic facts only, never `map-detail`.
   - Market research: `market-zips`, `market-neighborhoods`, `sold-zips` (verified investor sales per ZIP) and `sold-properties` (every sale row: price, dates, scores, equity, beds, baths, distressors).

   Record rows already carry `list_count`, `tag_count`, `hotness`, status, task totals, scores and skip-trace and mail fields. `details: true` adds the full record (list and tag names, county, beds, sqft, year, value, equity, owner age). `custom_fields: true` adds each custom field as `custom.<label>`, typed from the account's field definitions. Both cap at 250 records, so narrow the filter first. Over 5,000 rows in any source, narrow the search. These source names are also the names to give `plan_reads`. Independent reads can run together, including a private `delegate` with `tool: read_objective`. Give the teammate the goal, known inputs and coverage needed, not a job per page.
3. Read the manifest's `columns` (name, type, how many rows have it), then use the dataset ID in `analyze_data`:
   - `where` takes a value, a list, or a comparison: `gt`, `gte`, `lt`, `lte`, `between`, `ne`, `not_in`, `contains`, `exists`. A row missing a filtered value is reported as unverified, not dropped.
   - `group_by` takes up to three columns, and a date as `sale_date:month`.
   - `metrics` are `count`, `count_distinct`, `sum`, `avg`, `median`, `min`, `max` and `share` (percent true), over the whole set or per group. For a list column use its `_count`, e.g. the average of `list_count`.
   - `rank_by` orders any numeric result. For comparisons put the leads on the left and the full reference dataset on the right; the right side is ranked before matching.

   The preview is a sample. Calculations use the stored rows.
4. Check scope, dates, counts and coverage. Separate confirmed exclusions from rows with missing fields. If an input is missing, ask for it once and use the answer to continue. If coverage fails, explain the gap. Only the owner returns the combined result.

Investigations use named, unmetered reads only. `api-call` is for a direct standalone lookup of a published route without a named action. Never use it to bypass a restriction, pay for a detail, or write a record.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/open-api/open-api-integration|Open API Integration]]
- [[datasift/features/open-api/webhooks|Webhooks]]
<!-- end help articles -->
