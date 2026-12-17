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
2. **No invented endpoints.** If you can't find it on the portal, don't call it. Ask the operator in Discord instead.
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

Writes the key is documented for (same spec, 2026-12-09). `datasift_account.py` calls these. A create previews until `--commit`:

| What | Where |
|------|--------|
| SiftMap filter: list, create, update, delete, favorite | `https://map.reisift.io/filters/` |
| Records filter preset and folder | `POST /api/internal/filter-preset/` and `/api/internal/filter-preset-folder/` on the CRM base |
| Custom field, group, option, and a record's values | `POST /api/internal/custom-fields/`, `PATCH /api/internal/property/{uuid}/custom-field/update-values/` |
| Task: create, list, complete, presets, which records a task is on | `/api/internal/task/` and `/api/internal/task/{uuid}/property/` |
| Create a property | `POST /api/internal/property/` |
| Skip trace a property | `POST /api/internal/property/skip-trace/` |

---

## Shared clients (`clients/`)

| File | What it does |
|------|--------------|
| `datasift_auth.py` | Reads `DATASIFT_API_KEY`, builds headers, holds the base URLs |
| `datasift_account.py` | The one DataSift client. Counts, filter presets, lists, tags, records, message board, activity, SiftLine, tasks, custom fields, owners, deals, SiftMap, and any published route. `Account.request` is the HTTP call. Build new skills on this. Writes preview until `commit`; deletes and spending also need a confirm code in chat |
| `owner_current.py` | Whether the owner already on a property is still the person in the row. Owner 1 plus the other deed names. Does not write. SiftFTM keeps a copy in its own `clients/` folder |
| `datasift_catalog.json` | Every route DataSift publishes. The file in the repo is the current copy. |
| `throttle.py` | Human-paced gap between calls, shared across every client in a process |

On a property already in the account, call `owner-current` before changing the owner. It compares the row's name to Owner 1 and to the other names on the deed (the property's `secondary_owners`, up to four, from SiftMap). A match on one of those, with the same mailing, means the owner is current: do not update, swap, or merge. A new mailing comes back as `lookup` until it has been checked against other owners. The catalog has no owner-by-mailing route, and no swap or merge route. Those choices are the screen's modal. Do not patch the owner in their place. The agent action is `owner-current` on `datasift_account`. Apps call `decide` in `owner_current.py`.

---

## Property usage and credits

Property Usage is one monthly allowance shared by uploads, SiftMap, the API, and automations. One property is one use: opening its SiftMap details, adding it from SiftMap, or uploading a new address. A property already on the Records page is free to view in SiftMap, add again, or update. So is one already opened this month. The SiftMap filter `in_my_account_mode` (`in` or `not_in`) splits a search by whether the account already has the property. Searching, filters, counts, and CRM work are free. Skip trace and mail spend credits instead. It resets on the 1st.

- `usage` shows what is left. It reads `POST /api/internal/upload/usage/` (`property_usage`: `usage`, `limit`, `allowance_left`, `auto_use`, `usage_state`). `GET /api/internal/account/details/` is the documented route and currently returns 401 for a valid Open API key. Auto Use itself is `GET /api/internal/credits/settings/` (`auto_use_enabled`). `map-find` and `map-search` return basic facts, and say when a property is `saved` or `fetched_this_period`.
- `map-detail` and `add-from-map` are the only way an agent spends usage. Each one previews and needs a confirm code.
- Once the allowance is gone the API returns 402, unless Auto-use (pay with credits) is on. Auto top-up buys more credits. Both are in Settings, then Credits, for an owner, super admin, or admin. The API calls them Auto Use and Auto Add. Agents cannot change either.
- Records added before about January 2026 may lack DataSift's property id, so SiftMap can charge for them once more.

Rules: https://intercom.help/reisift/en/articles/17603450-understanding-property-usage · https://developers.datasift.ai/guides/property-usage-and-credits · SiftMap filter keys: [`siftmap-filters.md`](siftmap-filters.md)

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
