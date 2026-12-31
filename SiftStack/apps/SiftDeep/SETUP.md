# SiftDeep setup

Queue property research and track its progress. The queue works today and research providers are still pending.

[How SiftDeep fits into SiftOS (AI Operator)](SIFTOS.md) covers the workflow, responsibilities and a first test.

Use one deployment per customer, with its own database or volume, password and keys. Run these commands inside SiftDeep with Python 3.14, Node 22+ and a fresh virtual environment.

```powershell
python -m pip install -r requirements.txt
npm ci
npm run build
python -m unittest test_api -v
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Create .env only if missing. Set SIFTDEEP_DASHBOARD_PASSWORD and a separate random SIFTDEEP_WORKER_KEY. Generate each independently with `python -c "import secrets;print(secrets.token_hex(32))"`. Set SIFTDEEP_URL to http://127.0.0.1:8789 locally. Keep all secrets private.

Run `npm start` and open http://127.0.0.1:8789 as **operator**. The dashboard refreshes every four seconds. Settings issues the agent API key once. Rotating it disconnects earlier callers. Use that key only in the calling client. For UI development only, `npm run dev` serves Vite on port 5175 and proxies API requests to 8789.

On a disposable queue, add one synthetic address. In a second terminal run `python -m src.worker --check-queue`. The oldest job should finish as **failed / blocked** with the missing stages. This is a diagnostic, never run it against pending customer work. A crashed worker can leave a running job. Inspect it before marking it failed through the worker API. Never blindly replay uncertain work.

## Fly deployment plan

1. Use a dedicated app name in fly.toml, separate from the employee team. Create the Fly app and a persistent volume named deep_data in the same region as the single machine. Keep one Uvicorn process. The Dockerfile builds the dashboard and serves it on port 8080. The worker runs separately on a machine with approved source access.
2. Supply SIFTDEEP_DASHBOARD_PASSWORD and SIFTDEEP_WORKER_KEY as Fly secrets. Local storage is server-data/jobs.json plus agent-key.json. Back up the volume before updating. Rotate any previously exposed keys.
3. Optional Supabase storage requires its own project. Apply [siftdeep.sql](supabase/siftdeep.sql) and set both SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY on the server. Resolve any existing duplicate running jobs before adding the unique index. The agent key still uses the volume. Changing storage does not migrate jobs.
4. After release approval, deploy from this folder. Verify /api/health, HTTPS login at https://YOUR-APP.fly.dev, Settings, queue polling and an isolated test job. Set the separate worker's URL to the Fly address and give it only its worker key. Give Operator only its URL and agent key. The Supabase URL is never the app URL.
