---
type: map
load: always
---
# DataSift account → what to call

Every employee has **`datasift-account`** (tool `datasift_account`). Answer in business terms: the activity log, Hot column or SiftMap count. No tool names or JSON.

Shared account access is **read and preview only**. A preview is not a change. No confirmation, approval or alternate API route turns this tool into a write skill. Never say something was posted, added or changed without a successful specialist result. Delegation and transfers do not grant permission to write or spend usage.

Titles work wherever an id does (`"HOT Leads (Qualified)"`, `"Probate"`). If two match, the tool lists them — ask which.

Open the matching feature page. For multi-step reads: `plan_reads` → `read_dataset` → `analyze_data`. Check coverage against the requested outcome. See [[datasift/features/open-api/index]] for discovery and delegation.

## The 4 W’s of Data Management

Use these for every import, enrichment, handoff and campaign, including human uploads.

1. **Where did it come from?** Preserve the original property source and each phone's actual providers.
2. **Where has it been?** Record each completed step. Each verified skip trace gets the provider's completion tag on the property and its source tag on every retained phone it returned. Keep all sources on a shared number. A confirmed no-hit marks just the property. Pending or failed work earns neither.
3. **Where is it going?** Name the next eligible preset, person or playbook. Honor suppression and approvals.
4. **When did it happen?** Use the actual event date and the time if known. Keep the account, record and activity reference so the team can verify it.

TrestleIQ validates phones. Use **TrestleIQ Scored** on the property after all required numbers have verified results and at least one was scored. The phone tag is the dial tier. Preserve the sources that found the number.

Check the evidence before reporting a change. Never infer phone sources from a property tag. For phone performance, use the sources and dial tier at the time of the outcome. Count a shared number once in totals and show each matching provider separately. Flag missing history. See [[datasift/features/skip-tracing/index]].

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
| What's in a named column or phase | `column-cards` with their words | One page. Use `read_dataset` source `column-cards` for the entire phase. If several titles match, ask which. |
| Every lead or address on a board | `read_dataset` source `board`, `args: {"board":"Lead Management"}` | Use their board title. Resolves phases and follows all card pages. `siftline` alone is only the catalog. |
| When did this card enter a column | `card-history` | Needs column + card. |
| How many records match X / list counts | `record-count`, `lists`, `preset-count` | Prefer a saved preset when they name one. Account questions use Records filters. Read `record-filter-keys` before building one. |
| Absentee owners / free & clear / senior / owner-occupied **in the account** | Prefer `system-lists` (has the count on each row). Or `record-count` / `records` with `{"any_system_lists": ["Absentee Owners"]}` | Titles work. Never invent `absentee: true`. A system-list uuid on `any_lists` matches nothing. |
| Beds, baths, value, ZIP, neighborhood, status, board **in the account** | `record-count` / `records` with Records keys (`bedrooms`, `any_zip5`, `estimate_value`, `any_neighborhood`, `any_property_status`, `any_boards`) | These are properties already uploaded or added from SiftMap. SiftMap `beds_min` / `neighborhood` are a different search. |
| Average, total, share or breakdown over many rows: records, a preset, a board, SiftMap results, Sold Properties sales, deals, tasks, lists | `read_dataset` with that source | `analyze_data` with `where`, `group_by`, `metrics`. Custom fields: `custom_fields: true`. Use the property ZIP, not the mailing one. |
| What's in a saved filter / preset | `filter-preset`, `preset-records` | |
| Tags / phone tags | `tags`, `phone-tags` | |
| Statuses | `statuses` | |
| Tasks across the account | `tasks` | |
| Owner / phones / is this still the owner | `owner`, `owner-current` | |
| Deals | `deals` | |
| Account activity (imports, exports, bulk jobs) | `activity` | **Not** the property activity log. |
| Usage / credits / why is usage high | `usage`, `usage-history` | |
| Calls logged that day | `calls` | |
| **SiftMap** — how many in a zip/county, absentee, senior, sold flips | `map-search` | Shortcuts below. Which More Filters section and which plan: [[datasift/features/siftmap/index]]. `limit: 1`, answer `total`. Free. Do **not** open `map-detail` to count. Already in the account: `in_my_account_mode` `in` or `not_in`. |
| **Market Finder** — county health, investor sales, DOM, prices, inventory, top zips and neighborhoods, buy box match | `market-finder` with `county` and `state`. Add `property_types` when they named a type. | Market Finder filters by property type. `buy_box.match_percent` is the share inside the recommended ranges. Screen: [[datasift/features/market-research/index]]. Not a SiftMap count. |
| Rank leads against county ZIPs | `read_dataset` source `sold-zips` or `market-zips` | Rank the whole county before joining on `zip`. Their leads against the farm is `leads_overlay`. Infer Sold Properties vs Market Finder from the question if they did not name one. Best ZIP is not raw count alone: [[datasift/methodology-market-analysis]]. |
| Best ZIP / where to market / buy box / what flippers paid | Follow [[datasift/methodology-market-analysis]]. Full county analysis is `market_analysis`. Farm rank is `farm_rank`. Buy box is `buy_box`. What flippers paid stays History. | Type gate first. Sold Properties for sale-time criteria and its available months. SiftMap for a longer sales window and for History. |
| **Sold Properties** — list hit rate, score bands, distressor mix, sale addresses, sale-time criteria | `sold-properties` with `state`. Add `county` only when they named one. Leave it blank for the whole state. Plus the filters below. `top` is how many address rows (default 8). | Six months, typically a month behind. `sales` is the address table: address, county, sale amount of that recorded sale, sale date, investor score, distressors, and the other sale-row fields. `totals.list_hit_rate` is investor sales already on the DataSift list. Buyer and seller names stay off. Not doors per deal. A nine-month sales window is SiftMap. |
| Saved SiftMap filter / what it matches now | `map-filters` → `map-filter-search` | |
| Look up one address on the map (basic facts) | `map-find` | Free basics. |
| What county / state is this city, ZIP or county in | `place-lookup` with `place` (and `state` if known) | Free. One match gives county and FIPS. Several matches: ask which. Never guess from a city name. |
| Full SiftMap property dossier | `map-detail` | Direct pulls can spend property usage up to `detail_opens_per_pull` (default 1000). More than that: `plan_batch`, then `start_batch` once the operator approves. Do not split a pull by hand, use this to count, or delegate a charge. |
| Add map hits into the account | `add-from-map` | Quote/preview only. No import. |
| Post on the message board | `add-note` | Preview only. There is no general posting skill. Roma's comps, rehab, and underwrite can post only their own report, on an explicit direct request for that property and skill on this turn. |
| Move / add SiftLine card | `add-card`, `move-card` | Preview only. An installed write skill would be required to do it. |
| Something with no named action | `api-search` | `api-call` is for published reads or previews on a direct, standalone turn only. Never use it to bypass an investigation's allowlist. [[datasift/features/open-api/index|Open API]] |

## Which feature page

| Actions | Open |
|---|---|
| `record`, `find-record`, `records`, `record-count`, `add-property` | [[datasift/features/records/index]] |
| `record-log`, `record-notes`, `record-fields`, `record-documents`, `deals`, `add-note` | [[datasift/features/property-page/index]] |
| `record-cards`, `column-cards`, `card-history`, `add-card`, `move-card`, `siftline` | [[datasift/features/siftline/index]] |
| `record-tasks`, `tasks`, `task-presets`, `create-task` | [[datasift/features/tasks-and-appointments/index]] |
| `filter-preset`, `preset-count`, `preset-records`, `check-filter` | [[datasift/features/filters-and-views/index]] |
| `lists`, `system-lists`, `tags`, `phone-tags` | [[datasift/features/lists-and-tags/index]] |
| `statuses`, `set-status` | [[datasift/features/statuses/index]] |
| `owner`, `owner-current`, `update-owner`, `add-phones` | [[datasift/features/owners-and-phonebook/index]] |
| `activity` | [[datasift/features/dashboard-and-activity/index]], [[datasift/features/uploads/index]] |
| `calls` | [[datasift/features/dashboard-and-activity/index]], [[datasift/features/integrations/index]] |
| `usage`, `usage-history` | [[datasift/features/credits-and-usage/index]] |
| `me` | [[datasift/features/account-and-team/index]] |
| `map-search`, `map-find`, `map-detail`, `map-filters`, `add-from-map` | [[datasift/features/siftmap/index]] |
| `market-finder`, `sold-properties` | [[datasift/features/market-research/index]] |
| `visual-distress`, a sale's score | [[datasift/features/ai-scores/index]] |
| `skip-trace` | [[datasift/features/skip-tracing/index]] |
| `api-search`, `api-call` | [[datasift/features/open-api/index]] |
| mail, drips, sequences, marketing routines | [[datasift/features/direct-mail/index]], [[datasift/features/drip-campaigns/index]], [[datasift/features/sequences/index]], [[datasift/features/marketing/index]]. No send action. |

## SiftMap shortcuts

Which section and which plan: [[datasift/features/siftmap/index]]. These words go on the `map-search` query. The tool rewrites them, then drops them so a leftover word cannot widen the search.

| You say | Send |
|---|---|
| This zip / this county | `"zip": "32548"` or `"county": "Okaloosa", "state": "FL"` |
| Absentee | `"absentee": true` → owner does not live there |
| Senior (Pro distressor) | `"senior": true` |
| Flips in the last 6 months | `"flip": true` and `"sold_within_months": 6` |
| Single-family, condo, land, … | `"property_type": "single family"` |
| This neighborhood | `county`, `state`, `neighborhood`. See Pro Advanced Geography below. |

`limit: 1`, answer `total`. Account absentee (the Absentee Owners list) is a different number. Say “in your account” or “on SiftMap.”

### Pro Advanced Geography: neighborhood

1. Set **one county and state** as the SiftMap search area. Reuse the confirmed county from the conversation. Ask what's missing if a city, ZIP or neighborhood could refer to several counties.
2. In More Filters → Pro Advanced Geography → Neighborhood, type the start of the name. For `map-search`, pass it in the query, e.g. `{"county":"Wake","state":"NC","neighborhood":"Oakw","sold_within_months":6}`. `map-autocomplete` is for street addresses, not neighborhoods.
3. The county FIPS selects the autocomplete list. **Names match Sold Properties exactly.** Several matches are choices, not sales or property counts. Ask which one. No match means ask for the spelling or county; don't widen to the whole county.
4. Use the selected name with the original county, ZIP, dates and property filters. One match searches directly. Check `applied` before reporting `total`. For the Sold Properties comparison, pass those same exact names in `neighborhoods`.

## Sold Properties filters

`sold-properties` calls `GET /api/internal/market-finder/back-testing/filters/`, then the same query on `conversion/`, `insights/`, and `properties/`. `properties/` is the address table. Only the filters below are sent. Anything else raises. Why each call exists: [[datasift/features/market-research/index]].

| You pass | What goes on the query |
|---|---|
| county + state | `product_type=INVESTOR`, `states` = 2-digit state FIPS from the county code, `counties` = county FIPS |
| `months` | `dates`, repeated. `YYYY-MM` or `YYYY-MM-01`. Must be one of the months `filters/` returned. Blank means all of them. |
| `zips` | `zip_codes`, repeated. 5 digits. Several zips are **OR**. |
| `neighborhoods` | `neighborhoods`, repeated. The neighborhood name. Several are **OR**. |
| `property_types` / `exclude_property_types` | `advanced.property_type_group_include` / `exclude`. `sfr`, `condo`, `townhouse`, `mobile`, `multi family`, `land`. |
| `distressors` | `advanced.is_*=true`. Senior, high equity, tax delinquent (`is_recent_deliquent`), absentee, and the other `is_*` flags on the sale. Two flags are **OR**. Tax lien is `is_state_tax`, not tax delinquent. |
| `equity_min` / `equity_max` | `advanced.equity_percentage_est_min` / `_max` |
| `beds_min` / `beds_max` | `advanced.bedroom_count_min` / `_max` |
| `baths_min` / `baths_max` | `advanced.bath_count_min` / `_max` |
| `value_min` / `value_max` | `advanced.property_value_min` / `_max` |
| `year_built_min` / `year_built_max` | `advanced.year_built_min` / `_max` |
| `lot_sqft_min` / `lot_sqft_max` | `advanced.area_lot_sf_min` / `_max` |
| `in_my_records` | query `is_in_my_records=true`. Sales already in the account. Not an advanced key. |

Those advanced keys **AND** with each other and with zip, neighborhood, and the distressor group. `applyAllFilters=true` is sent whenever `advanced` is set. Without that flag the sales total stays put and only the in-our-list count changes.

Investor score is not one of these filters. Read `investor_score` on the result. `isInvestorSale` does not change this pull: `product_type=INVESTOR` is already investor sales.

Say `filters.applied`. Only Doors to Deal gives doors per deal. A preview, delegation or generic “yes” never authorizes a change. Roma needs separate direct permission for metered property details.

Docs: https://developers.datasift.ai/ · Skill runbook: installed `datasift-account` SKILL.md
