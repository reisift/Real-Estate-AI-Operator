# DataSift API — shared reference (all agents)

**Audience:** Atlas, Diggs, Reed, Roma, Quinn, and any future AI employee
**Product:** DataSift (formerly REISift) is the **system of record** for this team. Any skill that touches customer or property data reads or writes through DataSift.

---

## ALWAYS check the developer portal first

### https://developers.datasift.ai/

**Every time** you build, change, or debug a DataSift call, pull fresh information from the developer portal. Do not rely on memory, old notes, or a previous session's output — endpoints, request/response shapes, and auth rules change.

| Spec | URL |
|------|-----|
| DataSift API (CRM + SiftMap sections) | https://developers.datasift.ai/apis/datasift |
| Raw OpenAPI spec | https://developers.datasift.ai/_bundle/apis/datasift.json?download (YAML: `datasift.yaml?download`) |
| Guides (auth, rate limits) | https://developers.datasift.ai/guides/quickstart |

The portal is a JavaScript app — plain HTTP fetches of page URLs return an empty shell. Pull the raw spec link above when you need schemas.

Rules:

1. **Portal wins.** If this file, a `SKILL.md`, or a client in `clients/` disagrees with the portal, the portal is correct. Fix the local doc/skill afterward.
2. **No invented endpoints.** If you can't find it on the portal, don't call it unless a named `datasift_account` method already uses a route that answered on this Open API key. Those captured routes are in [`siftline.md`](siftline.md), [`statuses.md`](statuses.md), and [`sequences.md`](sequences.md). `api-call` still stays on the published catalog.
3. **Look up the schema before writing code.** Pull the exact request body and response shape from the `spec.yaml` for the operation you're using.
4. **When a call fails or looks off** (4xx, missing fields, unexpected shape), re-check the portal before retrying or guessing.

---

## Auth

Never hardcode keys. Read from environment (Fly secrets / local `.env`):

| Env var | Purpose |
|---------|---------|
| `DATASIFT_API_KEY` | Open API key shared by every agent and skill |
| `REISIFT_API_KEY` | Legacy alias — only read if `DATASIFT_API_KEY` is unset |

Header (confirm current format on the portal):

```http
Authorization: Api-Key <DATASIFT_API_KEY>
Accept: application/json
```

The key is the only credential. No DataSift email, no password, no JWT, no `POST /api/token/`. A skill that asks a user to log in, or that mints a bearer token, is wrong. Re-check the spec before adding a call. Pulled 2026-12-09 from the raw spec URL above. Global security on that file is `ApiKeyAuth`.

Where keys live: [`guides/API_KEYS_AND_SECRETS.md`](../guides/API_KEYS_AND_SECRETS.md). Never paste keys or tokens into Discord.

---

## Base URLs

| System | Base URL | What lives here |
|--------|----------|-----------------|
| CRM | `https://apiv2.reisift.io` | The account's records — properties, owners, phones, tags, lists, SIFTline boards, tasks, messages, custom fields |
| SiftMap | `https://map.reisift.io` | Nationwide property dataset — sale/mortgage/MLS history, owner portfolios, AI scores |

Same key works on both. Don't mix endpoints between them.

These are capabilities of the Python client and API key (same spec, 2026-12-09), **not permissions granted to chat**. The shared `datasift_account` tool can read and preview CRM changes but cannot commit them, even with a confirmation code. A write needs a dedicated installed skill. Roma's comps and rehab skills can each post their own generated report only when directly authorized for that skill and address on the current turn. A delegated request or transfer cannot authorize a write.

| What | Where |
|------|--------|
| SiftMap filter: list, create, update, delete, favorite | `https://map.reisift.io/filters/` |
| Records filter preset and folder | `POST /api/internal/filter-preset/` and `POST /api/internal/filter-preset-folder/` with `{"title","type":"properties","permissions":[]}`. Folder names: [`records-filters.md`](records-filters.md). SiftMap saved filters have no folders: [`siftmap-filters.md`](siftmap-filters.md) |
| Custom field, group, option, and a record's values | `POST /api/internal/custom-fields/`, `PATCH /api/internal/property/{uuid}/custom-field/update-values/`. Types and group create: [`custom-fields.md`](custom-fields.md) |
| SiftLine boards, cards, and phases | Published board and card routes. Phase list/create: `GET/POST /api/internal/siftline/board/{uuid}/column/`. [`siftline.md`](siftline.md) |
| Property statuses | Dropdown: `GET/POST /api/internal/custom-status/`, on/off `PATCH` `is_active`. Global buckets: `GET /api/internal/global-status/`. [`statuses.md`](statuses.md) |
| Sequences | Not in the published spec. `GET/POST /api/internal/sequence/` and `/sequence-folder/`. [`sequences.md`](sequences.md) |
| Task: create, list, complete, presets, which records a task is on | `/api/internal/task/` and `/api/internal/task/{uuid}/property/` |
| Search or count records already in the account | `POST /api/internal/property/` with the GET override. Filters in `query.must`. Keys and folder names: [`records-filters.md`](records-filters.md) |
| Create a property | `POST /api/internal/property/` |
| Skip trace a property | `POST /api/internal/property/skip-trace/` |

---

## Shared clients (`clients/`)

| File | What it does |
|------|--------------|
| `datasift_auth.py` | Reads `DATASIFT_API_KEY`, builds headers, holds the base URLs |
| `datasift_account.py` | Shared Python client for records, lists, filters, boards, tasks, owners, deals, SiftMap and other published routes. `Account.request` is the HTTP call. The client supports explicit commits and confirmation codes for risky writes. `app/skills.py` and `app/jobs.py` enforce the narrower chat permissions. |
| `owner_current.py` | Whether the owner already on a property is still the person in the row. Owner 1 plus the other deed names. Does not write. SiftFTM keeps a copy in its own `clients/` folder |
| `datasift_catalog.json` | Every route DataSift publishes. The file in the repo is the current copy. |
| `throttle.py` | Human-paced gap between calls, shared across every client in a process |

On a property already in the account, call `owner-current` before changing the owner. It compares the row's name to Owner 1 and to the other names on the deed (the property's `secondary_owners`, up to four, from SiftMap). A match on one of those, with the same mailing, means the owner is current: do not update, swap, or merge. A new mailing comes back as `lookup` until it has been checked against other owners. The catalog has no owner-by-mailing route, and no swap or merge route. Those choices are the screen's modal. Do not patch the owner in their place. The agent action is `owner-current` on `datasift_account`. Apps call `decide` in `owner_current.py`.

---

## Property usage and credits

Property Usage is one monthly allowance shared by uploads, SiftMap, the API, and automations. One property is one use: opening its SiftMap details, adding it from SiftMap, or uploading a new address. A property already on the Records page is free to view in SiftMap, add again, or update. So is one already opened this month. The SiftMap filter `in_my_account_mode` (`in` or `not_in`) splits a search by whether the account already has the property. Searching, filters, counts, and CRM work are free. Skip trace and mail spend credits instead. It resets on the 1st.

- `usage` shows what is left. It reads `POST /api/internal/upload/usage/` (`property_usage`: `usage`, `limit`, `allowance_left`, `auto_use`, `usage_state`). `GET /api/internal/account/details/` is the documented route and currently returns 401 for a valid Open API key. Auto Use itself is `GET /api/internal/credits/settings/` (`auto_use_enabled`). `map-find` and `map-search` return basic facts, and say when a property is `saved` or `fetched_this_period`.
- In a direct account request, `map-detail` can open up to the agent's `detail_opens_per_pull` (default 1,000) per call without a code. A larger set goes through `plan_batch` (free count, quoted steps, usage and time) and `start_batch` after the operator approves in a later message; it runs as background steps of a few minutes each (`app/batch.py`). `add-from-map` is preview-only in chat. Never split a pull by hand. Searches and neighborhood autocomplete don't open details.
- A direct comps or rehab run needs separate, explicit property-usage approval for that address before opening new details. A delegated run cannot spend usage. For a free detail read, the skill must have observed `fetched_this_period: true` from SiftMap; a saved record alone is not proof.
- Once the allowance is gone the API returns 402, unless Auto-use (pay with credits) is on. Auto top-up buys more credits. Both are in Settings, then Credits, for an owner, super admin, or admin. The API calls them Auto Use and Auto Add. Agents cannot change either.
- Records added before about January 2026 may lack DataSift's property id, so SiftMap can charge for them once more.

Rules: https://intercom.help/reisift/en/articles/17603450-understanding-property-usage · https://developers.datasift.ai/guides/property-usage-and-credits · SiftMap filter keys: [`siftmap-filters.md`](siftmap-filters.md) · Records filter keys: [`records-filters.md`](records-filters.md)

---

## Complete account reads

`read_dataset` is a shared runtime tool, not an API endpoint. It requires the installed, routed account reader. `app/datasets.py` checks source inputs and page coverage; `app/calculations.py` filters, groups, ranks and joins the stored projections. The operator-facing controller and private `read_objective` investigators use only named unmetered reads during an investigation. `api-search` discovers published operations; it does not authorize arbitrary URLs, writes or metered opens.

- A board read resolves the title from `GET /api/internal/siftline/board/`, then reads its `columns` there or on `GET /api/internal/siftline/board/{uuid}/`. If DataSift doesn't return a verifiable phase list, stop. One card page is `GET /api/internal/siftline/board/column/{column_uuid}/card/` with `limit` and `offset`. Check each phase's count; advance by actual rows received. A card ID identifies a placement. Deduplicate properties by property UUID and retain their phases.
- `column-cards`, filtered `records`, `preset-records` and `tasks` also support complete collection. The CRM limit per collection is 5,000 rows or 200 page requests, including retries. Missing pages, a changing count, duplicate row IDs or ignored filters block completeness. A missing address field can trigger up to 20 free CRM record reads per collection, never a SiftMap detail. Label any remaining gaps.
- `market-zips` and `sold-zips` require the distinct five-digit ZIPs from `paginated/` to match its reported total. `market-finder` shows at most 25; that display cap does not limit the dataset. `sold-zips` uses only the ZIP universe from Market Finder, not its transaction counts. It refuses more than 200 ZIPs.
- `sold-zips` validates months against `back-testing/filters/`. `last_months` selects the latest consecutive months available; report their actual dates. Read `selectedTotals.investorTransactions` on `back-testing/conversion/` once for the county and once per ZIP with the same query plus `zip_codes`. Refuse a ranking when ZIP totals don't reconcile to the county. Never count the `properties/` address rows as investor transactions.
- `market-neighborhoods` is `paginated/` with `geo_group=neighborhood`: distinct codes must match the total.
- `sold-properties` pages `back-testing/properties/` at `limit=500` with the same query as `sold-zips` (`last_months` or `months` required, plus the Sold Properties filters). The total must hold steady and `transaction_id`s must be unique. Over 5,000 sales it refuses. Buyer and seller names are dropped. Use it for questions about the sales themselves (average price, equity, distressor mix), not for the investor-transaction rank.
- `siftmap` is `POST /properties/search/` on the map base with the `map-search` query. `result_index` is the 1-based first row, `size` up to 100, and `total_results` is checked against the rows received. Only basic search fields; never `map-detail`. `siftmap-filter` reads a saved SiftMap filter the same way.
- `deals`, `usage-history`, `lists`, `system-lists`, `tags`, `phone-tags`, `filter-presets` and `custom-fields` page their existing CRM routes under the same coverage rules.
- Record rows from `POST /api/internal/property/` already include `list_count`, `system_list_count`, `tag_count`, `hotness`, `status`, task totals, scores, skip-trace and mail fields. `details: true` adds `GET /property/{uuid}/` (list and tag names, county, beds, baths, sqft, year, value, equity, owner age). `custom_fields: true` adds `GET /property/{uuid}/custom-field/` values as `custom.<label>`, typed from `/custom-fields/` (text, number, money, date, boolean, select, multiselect, phone, url). There is no bulk custom-field route, so both cap at 250 records per read.
- `place-lookup` is `POST /properties/search-autocomplete/` on the map base. Only `zip`, `municipality`, `county` and `neighborhood` hits are kept (address hits carry owner names). Each hit has `state` and `counties: [{fips, county_name}]`. A bare city name returns many states; a ZIP or city can span several counties. Board and records rows with no county get it from this lookup by ZIP, only when the ZIP is in one county of the row's own state, tagged `county_source: zip lookup`. Up to 60 ZIPs per read.
- Projections keep every useful column, flatten nested objects to `parent_child`, and turn value lists into a `_count` column. Owner, buyer and seller names, emails and phone numbers are dropped (teammate names stay on tasks and usage). `analyze_data` metrics: `count`, `count_distinct`, `sum`, `avg`, `median`, `min`, `max`, `share`. Numbers stored as text (`"$1,200"`, `"45%"`) are parsed at calculation time; unparseable values are counted as invalid, not zero.

## Market Finder and Sold Properties

Both products are `GET /api/internal/market-finder/` on the CRM base. The portal splits them into Market Map, Buy Box, and Sold Properties. Sold Properties paths still say `back-testing`. The spec lists `parameters: []` on all of them. `datasift_account` actions: `market-finder` (county and state) and `sold-properties` (state, county only when named). Why each call exists is `brain/datasift/features/market-research/index.md`.

| Route | Used by |
|---|---|
| `GET .../states/` | `sold-properties` when no county is named. `abbreviation` and `code` (Ohio is `39`). |
| `GET .../counties/?state=NC` | Both actions, when a county is named. `code` is the county FIPS. |
| `GET .../metrics/?fips=` | `market-finder`. County card. Repeat `propertyTypes[]` to filter: `single_family_residence`, `condo`, `townhouse`, `mobile_home`, `multi_family_residential`, `land_residential`. Proven live 2026-12-21 on Citrus County, FL. |
| `GET .../metrics/property-types/?fips=` | `market-finder`. Mix by property type. |
| `GET .../paginated/?fips=` with `geo_group` of `zip` or `neighborhood` | `market-finder`. Zip and neighborhood ranking. Page is `offset` and `limit`. Same `propertyTypes[]` filter as the county card. |
| `GET .../counties/neighborhoods/?fips=` | `market-finder`. Neighborhood names. Also the SiftMap Advanced Geography autocomplete: set the county on `map-search` first, then match the typed name against this list. The strings are the Sold Properties `neighborhoods` values. |
| `GET .../buy-box/recommendations/?fips=` | `market-finder`. Calculate ranges. |
| `GET .../buy-box/metrics/` | `market-finder`. Match inside those ranges. Each bound is the same key twice. |
| `GET .../counties/zips/` and `GET .../boundaries/` | Published. Neither action calls them. |

## Sold Properties filters

Portal page: https://developers.datasift.ai/apis/datasift/sold-properties. The published spec lists `parameters: []` on all four routes. A query name the server does not know is ignored. `sold-properties` on `datasift_account` only sends the names below, checked live on `conversion/`, `insights/`, and `properties/`.

| Route | Role |
|---|---|
| `GET /api/internal/market-finder/back-testing/filters/?product_type=INVESTOR` | The months. `product_type` is required. The body is `{dates: [YYYY-MM-01, ...]}`. |
| `GET .../back-testing/conversion/` | Sales, investor sales, in-our-list, list hit rate. Same query as insights. |
| `GET .../back-testing/insights/` | Score, distressor, price, year, bed, bath, and property-type bands for that query. |
| `GET .../back-testing/properties/` | The sale rows. `{items, total}`. Same query, plus `limit` and `page`. Each item has `property_address`, `property_city`, `state`, `property_zip`, `county`, `sale_amount`, `sale_date`, `investor_score`, and `distressor_data`. The published schema is an empty array item. `sold-properties` returns those address rows. A state pull sends `states` and no `counties`. Buyer and seller names stay off the agent result. |

| Query | Rule |
|---|---|
| `product_type=INVESTOR` | Investor sales. `ALL` is rejected. `isInvestorSale` does not change the total. |
| `states` | 2-digit state FIPS, the first two of the county code. Not `NC`. |
| `counties` | County FIPS. |
| `dates` | Repeat the key, one `YYYY-MM-01` from `filters/` per month. |
| `zip_codes` | Repeat the key. Several zips are OR. `zips` and `property_zip` are ignored. |
| `neighborhoods` | Repeat the key. The neighborhood name. Several are OR. |
| `is_in_my_records=true` | Sales already in the account. Inside `advanced` this name is ignored. |
| `applyAllFilters=true` | Required or `advanced` only moves the in-our-list count and leaves the sales total alone. |
| `advanced` | JSON. See the keys below. |

`advanced` keys that change the sales total:

- `property_type_group_include` / `property_type_group_exclude`: `single_family_residence`, `condo`, `townhouse`, `mobile_home`, `multi_family_residential`, `land_residential`
- a distressor flag set to `true`: `is_senior_homeowners`, `is_high_equity`, `is_recent_deliquent` (tax delinquent), `is_absentee_owners`, and the other `is_*` flags on the sale. Two flags are OR. `is_state_tax` is the tax lien, not tax delinquent. `distressors_include` is ignored.
- `equity_percentage_est_min` / `_max`, `bedroom_count_min` / `_max`, `bath_count_min` / `_max`, `property_value_min` / `_max`, `year_built_min` / `_max`, `area_lot_sf_min` / `_max`

Those numeric keys and the property-type lists AND with the distressor group, the zips, and the neighborhoods. Investor-score names (`investor_score_min`, `investor_score`, `model_score_min`, and the other score suffixes tried) did not change the total. The score mix is the `investor_score` band on `insights/`.

---

## How agents use this

1. Open https://developers.datasift.ai/ and find the operation.
2. Use the shared clients in `clients/` when they cover the call; extend them rather than writing one-off HTTP.
3. In a skill's `SKILL.md`, link the portal page for each endpoint it uses and list required env vars.
4. If account or key scope is unclear, ask the operator **before** writing data.

---

## Maintenance

| When | Do this |
|------|---------|
| Portal shows a new or changed endpoint | Update the affected skills/clients; note it in the changelog below |
| Auth format changes | Update this file + `guides/API_KEYS_AND_SECRETS.md` the same day |
| New agent joins | Their `CLAUDE.md` must say: read `reference/datasift-api.md` and check https://developers.datasift.ai/ for fresh info |

### Changelog

| Date | Note |
|------|------|
| 2026-12-04 | Consolidated all DataSift reference docs into this single file. Source of truth = https://developers.datasift.ai/ |
| 2026-12-04 | Portal moved: API docs now at `/apis/datasift`, spec at `/_bundle/apis/datasift.json`. Record lookup uses `GET /api/internal/property/autocomplete/?address=` first (prefix match on stored address — abbreviate `Road`→`Rd`, `Florida`→`FL`). |
| 2026-12-04 | Clients trimmed to read-only `datasift_auth.py` + `datasift_crm.py` (API key only). SiftMap client removed until a skill needs it. |
| 2026-12-09 | Spec re-checked. The key creates SiftMap filters, records filter presets, custom fields, tasks, and properties. Email, password, and JWT are not a credential. |
| 2026-12-10 | `datasift_account.py` rebuilt as the shared library for the whole API. A preset is counted by reading it, compiling its filter, and asking the records page for the count. Bulk, dialer, SMS, and billing routes follow https://developers.datasift.ai/guides/acceptable-use |
| 2026-12-13 | `owner_current.py`: before an owner write on a property already in the account, compare Owner 1 and the other deed names. No owner-by-mailing, swap, or merge route. |
| 2026-12-14 | `datasift_crm.py` folded into `datasift_account.py`. One client per account. `Account.request` is the HTTP call. |
| 2026-12-17 | `market-finder` and `sold-properties` on `datasift_account`. Routes from the Market Map, Buy Box, and Sold Properties pages. County is `fips`. Buy-box bounds and sold months repeat the same query key. Spec lists those parameters as empty. |
| 2026-12-17 | Sold Properties filters that change the sales total: `dates`, `zip_codes`, `neighborhoods`, `is_in_my_records`, and `advanced` plus `applyAllFilters=true`. Distressor flags are OR. Score is a result band, not a request filter. |
| 2026-12-17 | Market Finder and Sold Properties documented as one prefix. `sold-properties` also reads `properties/` for the address rows. `counties/zips/` and `boundaries/` stay unused by the actions. |
| 2026-12-18 | Documented whole-board pagination and full county ZIP comparisons. Investigations use the shared client and existing task storage; no new DataSift route. |
| 2026-12-18 | `read_dataset` gained `siftmap`, `siftmap-filter`, `sold-properties`, `market-neighborhoods`, `deals`, `usage-history` and the catalog sources, plus `details` and typed `custom_fields` on records. `analyze_data` gained comparisons, multi-column and date grouping, and sum/avg/median/min/max/share. Shapes checked live against the account. |
| 2026-12-21 | Market Finder `propertyTypes[]` filters the county card and the ZIP/neighborhood tables. Full group names only. Proven on Citrus County, FL. |
