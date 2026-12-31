# SiftFTM API

This app runs on Fly. Supabase stores the runs. The address an agent calls is the Fly app, and it changes with the name you gave that app: `https://<your-app>.fly.dev`. That host serves the page and every path below. `http://localhost:5174` and `http://localhost:8788` exist only while `npm run dev` is running on this computer. A `supabase.co` URL is not this API.

A county scraper does not use an agent key. It posts a finished upload to `POST /api/runs`. An agent that calls this app uses the key from Settings. See [the optional inbox helper](skill/SKILL.md) and [the current SiftOS integration status](SIFTOS.md).

## Auth

Settings → **Create key**. The page shows the key once.

Agent calls send it as:

```
Authorization: Bearer <key>
```

`Authorization: Api-Key <key>` is accepted too. A missing or wrong key is `401`. The key is not required for the page, for `GET /api/runs`, or for `POST /api/runs`.

Do not print the key. Do not paste it into chat.

## Agent call

### `POST /api/inbox/check`

One look at one Dropbox folder. Nothing polls. The folder has to be a county and list already saved on Settings.

Auth required.

```json
{ "county": "Knox", "list": "Probate" }
```

`200`

```json
{
  "folder": "/SiftFTM/Knox/Probate",
  "files": [
    { "name": "page-1.jpg", "path": "/SiftFTM/Knox/Probate/page-1.jpg", "size": 120000, "kind": "image" },
    { "name": "cases.csv", "path": "/SiftFTM/Knox/Probate/cases.csv", "size": 4000, "kind": "sheet" }
  ],
  "note": "Sheets in this folder can be saved with src/sheet_drop.py. Photos and PDFs are listed and not read."
}
```

Files are images, PDFs, and spreadsheets in that folder only, not subfolders. `kind` is `image` or `sheet`. A sheet is `.csv`, `.tsv`, or `.xlsx`. A Google Sheet is exported to one of those and dropped in the folder. This call does not download the file and does not write a DataSift row.

### `POST /api/inbox/file`

Download one spreadsheet from that folder. Auth required. The name is the file name only, not a path.

```json
{ "county": "Knox", "list": "Probate", "name": "cases.csv" }
```

`200` is the file bytes. A photo or PDF is `400`. Over 8 MB is `400`.

`src/sheet_drop.py` calls the check, then this, then `account_save.save_rows`. Without `--commit` it only prints the count.

| Status | Meaning |
|---|---|
| 400 | No county or list, Dropbox is not connected, or the body is wrong |
| 401 | No key yet, or the key was rejected |
| 404 | That county and list were never added on Settings |
| 502 | Dropbox did not answer |

## The page

These are what Settings uses. An agent does not need them.

| Method | Path | Body | Result |
|---|---|---|---|
| `GET` | `/api/health` | | `{ ok, service, port, store }` |
| `GET` | `/api/agent-key` | | `{ set, hint }` The hint is the last four characters. The full key is never returned. |
| `POST` | `/api/agent-key` | | `{ key, hint }` Creates or replaces the key. The old key stops working. |
| `GET` | `/api/account` | | Status names, task presets, tags, phone tags, and the users this key can see. `connected` is false when `DATASIFT_API_KEY` is missing. `502` when DataSift does not answer. |
| `GET` | `/api/rules` | | `{ rules, whens }`. Each rule is a when, a do, and a value. `Off` does nothing. `whens` is the condition list, including the owner cases. |
| `PUT` | `/api/rules` | `{ "rules": [{ "id", "when", "do", "value" }] }` | Saves them. An upload does not apply them yet. Swap and merge are not calls. |
| `GET` | `/api/webhook` | | `{ url }` |
| `PUT` | `/api/webhook` | `{ "url": "https://..." }` | Saves it. Blank clears it. Anything that is not `http` or `https` is `400`. |
| `GET` | `/api/inbox` | | `{ root, folders, lists, connected }` |
| `PUT` | `/api/inbox` | `{ "root": "SiftFTM", "folders": [{ "county": "Knox", "list": "Probate" }] }` | Saves the pairs. The list has to be one of `lists`. |
| `POST` | `/api/inbox/folders` | | Creates each saved folder in Dropbox. `409` from Dropbox means it already exists and is reported as `exists`. |

`lists` comes from `src/county_lists.md`. `connected` is true when the three `DROPBOX_` lines are set. Dropbox is optional. A county pull does not use it.

## County machine

### `POST /api/runs`

No agent key. `src/account_save.py` posts this after a committed upload.

```json
{
  "started": "2026-12-14T01:00:00+00:00",
  "finished": "2026-12-14T01:00:00+00:00",
  "committed": true,
  "blocked": false,
  "stages": [{
    "name": "Probate",
    "status": "ok",
    "detail": "created 2, updated 1, failed 0",
    "records": 3,
    "uploaded": 3,
    "seconds": 0
  }],
  "costs": []
}
```

`name` is the list. More than one list in the same upload is joined in that field. `records` is how many rows were handled. `uploaded` is how many were created or updated.

`started` is required. `201` returns the saved run, including its `id`.

### `GET /api/runs`

The run log the page shows. `{ runs, totals, byList }`.

## When an upload finishes

If a webhook URL is saved and the run is `committed`, the app POSTs this to that URL. `run` is the same object as above: the list, how many records, how many were added. An agent on that URL checks the DataSift account. A dead URL does not drop the run. The timeout is 5 seconds.

```json
{ "event": "upload.completed", "run": { } }
```

That is this app calling out. The agent key is the other direction: an agent calling in.
