# DataSift API — shared reference (all agents)

**Audience:** Atlas, Diggs, Roma, Quinn, and any future AI employee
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

Where keys live: [`guides/API_KEYS_AND_SECRETS.md`](../guides/API_KEYS_AND_SECRETS.md). Never paste keys or tokens into Discord.

---

## Base URLs

| System | Base URL | What lives here |
|--------|----------|-----------------|
| CRM | `https://apiv2.reisift.io` | The account's records — properties, owners, phones, tags, lists, SIFTline boards, tasks, messages, custom fields |
| SiftMap | `https://map.reisift.io` | Nationwide property dataset — sale/mortgage/MLS history, owner portfolios, AI scores |

Same key works on both. Don't mix endpoints between them.

---

## Shared clients (`clients/`)

| File | What it does |
|------|--------------|
| `datasift_auth.py` | Reads `DATASIFT_API_KEY`, builds headers, holds the base URLs |
| `datasift_crm.py` | Read-only CRM client: address autocomplete (records page), address search, record, messages, custom fields, SIFTline cards, activity, tasks |
| `throttle.py` | Human-paced gap between calls, shared across every client in a process |

There is no SiftMap client yet and no write methods. Add them when a skill needs them, after checking the portal.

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
