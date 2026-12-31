# SiftDeep API

FastAPI provides /docs and /openapi.json. Those routes describe the schema publicly. No credentials or records belong in examples. Use HTTPS outside localhost. One customer per installation.

- GET /api/health checks configuration and storage. It says nothing about research coverage.
- Browser login uses HTTP Basic as operator. GET /api/jobs reads the queue. POST /api/jobs queues an address or addresses. GET /api/agent-key shows a hint. POST rotates the agent key. Browser writes require X-SiftDeep-Dashboard set to 1.
- With the agent Bearer key, POST /api/agent/jobs with `{"targets":[{"record":"00000000-0000-4000-8000-000000000001","address":"1 Example St"}]}`. Keep each returned jobs entry's id and record. GET /api/agent/jobs/{id} returns job. Address-only requests are unlinked and never authorize writeback. Reconcile with the dashboard before retrying a timed-out submission. The queue does not deduplicate submissions.
- With the distinct worker Bearer key, POST /api/jobs/claim takes the oldest waiting job or returns a null job. POST /api/jobs/{id}/finish accepts status failed or done, stage, detail, optional files and note. Done requires findings. A worker cannot reassign the record. Upgrade old workers before switching servers.

Wrong credentials return 401, missing dashboard header 403, unknown lookup 404, busy queue or stale transition 409, invalid input 422 and unavailable storage 503. See [the app-local adapter](clients/siftdeep.py). No result itself grants permission to publish.

## Saved record filters

With dashboard login and X-Sift-Preview set to 1, GET /api/sift/presets returns folder and preset names. POST /api/sift/properties/search takes presetUuid and an optional offset. It returns a count and at most 25 property IDs and addresses per page. There is no contact export, send or automatic enqueue. A match alone is never permission to act.

Use the default demo mode for synthetic data. Only on an approved private installation for one account, explicitly set SIFTDEEP_PRESET_MODE to datasift and DATASIFT_API_KEY on the backend, then restart. That gives everyone with dashboard access read access to the connected account's preset names and matching property addresses. Verify the account before sharing access. A missing key, empty preset, unsupported filter or failed request stops the preview. Keep credentials out of browser code. No live DataSift validation has been performed.
