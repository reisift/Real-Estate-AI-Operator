# SiftDeep API

The page is `https://<your-app>.fly.dev` after you name the Fly app. `http://localhost:5175` is only while `npm run dev` is running here. The API on this computer is `http://localhost:8789`. A `supabase.co` URL is not this API.

The agent key is created on the page. Send it as `Authorization: Bearer <key>`. `Api-Key <key>` is also accepted. The page's own add button does not use the key.

## Add from the page

`POST /api/jobs`

```json
{ "address": "123 Main St, Knoxville, TN" }
```

or

```json
{ "addresses": ["123 Main St, Knoxville, TN", "456 Oak Ave, Knoxville, TN"] }
```

Returns the new jobs. They sit at `waiting`. Oldest waiting runs first.

## Add from an agent

`POST /api/agent/jobs`

Same body. Requires the agent key.

## Claim the next job

`POST /api/jobs/claim`

Requires the agent key. Returns `{ "job": null }` when nothing is waiting. Returns `409` when one job is already `running`. The worker uses this. Do not claim two at once.

## Finish

`POST /api/jobs/<id>/finish`

Requires the agent key.

```json
{
  "status": "done",
  "stage": "writeback",
  "detail": "Breakdown posted on the message board.",
  "record": "<uuid>",
  "note": "Deep prospect\n...",
  "files": [{ "name": "report.pdf", "dropbox": "" }]
}
```

`status` is `done` or `failed`.

## Read

`GET /api/jobs` returns `{ "jobs": [...] }`. Newest first. No key.

`GET /api/health` returns `{ "ok": true }`.

## What the worker writes to DataSift

The message board post is `POST https://apiv2.reisift.io/api/internal/property/<uuid>/message/` with `{ "message": "<breakdown>" }` and `authorization: Api-Key`. That only happens with `python src/worker.py --commit`.

Finding the record is the address autocomplete on that same host. One match. Zero or many and the job fails.

There is no file-attach call in this app. A PDF named on the job is not uploaded to the record yet.
