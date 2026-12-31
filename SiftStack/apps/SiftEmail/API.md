# SiftEmail API · simulation only

Start with [setup](START_HERE.md). FastAPI serves /docs and /openapi.json. Health is GET /api/health. Use Bearer authentication for jobs.

1. With the API key, PUT /api/jobs/{job_id} using a new UUID and the JSON below. Retrying the same body returns the existing job. A different body needs a new ID. GET that job to inspect the immutable plan, revision, phase and per-contact statuses. POST its /cancel route before submission to cancel.
2. With the separate review key, POST /api/jobs/{job_id}/submit?revision={revision} after inspecting the preview. This exercises the workflow only. Submission is distinct from delivery. Suppressed and repeat contacts, owners or records for that touch drop out without replacements.
3. Simulate an event with the review key at POST /api/jobs/{job_id}/events. Send a unique event_id UUID, contact and kind (suppress, delivered, replied or failed). Replay the same event safely. Suppression applies to future submissions in this process. Agent code polls for results. No event triggers another send or CRM update.

```json
{"account":"demo","preset":"ready","touch":"first","sender":"test","recipients":[{"record":"r1","owner":"o1","contact":"demo-a","subject":"Hello","message":"Example"}]}
```

Only demo contact IDs are accepted. A job has 1–500 unique recipients. Missing configuration returns 503, wrong credentials 401, wrong account 403, unknown job 404, conflicting reuse or state 409 and invalid inputs 422. See [the client](clients/siftemail.py) for the two caller operations. No employee is wired to it.

## Browser

FastAPI serves the Vite build at / and /settings. Use HTTP Basic as operator with a unique SIFTEMAIL_DASHBOARD_PASSWORD. The app never shares the API or reviewer keys with the browser. GET /api/dashboard returns summaries for this installation. GET /api/dashboard/jobs/{job_id} returns the preview and latest states. POST /api/dashboard/example requires the X-Sift-Preview header set to 1 and a configured demo account. It creates one synthetic preview only. Missing or reused dashboard credentials disable browser access. Use HTTPS outside localhost.

## Saved record filters

With dashboard login and X-Sift-Preview set to 1, GET /api/sift/presets returns folder and preset names. POST /api/sift/properties/search takes presetUuid and an optional offset. It returns a count and at most 25 property IDs and addresses per page. There is no contact export, send or automatic enqueue. A match alone is never permission to act.

Use the default demo mode for synthetic data. Only on an approved private installation for one account, explicitly set SIFTEMAIL_PRESET_MODE to datasift and DATASIFT_API_KEY on the backend, then restart. That gives everyone with dashboard access read access to the connected account's preset names and matching property addresses. Verify the account before sharing access. A missing key, empty preset, unsupported filter or failed request stops the preview. Keep credentials out of browser code. No live DataSift validation has been performed.
