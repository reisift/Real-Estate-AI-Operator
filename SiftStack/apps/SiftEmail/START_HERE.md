# SiftEmail · isolated simulation

Inspect a campaign’s audience, subject lines, messages and outcomes. The dashboard simulates email delivery.

[How SiftEmail fits into SiftOS (AI Operator)](SIFTOS.md) covers the workflow, responsibilities and a first test.

Run from this folder with Python 3.14 in a fresh virtual environment and Node 22 or newer. Use synthetic records only. Nothing is sent. The optional preset browser is read-only. It cannot enroll records, update the CRM, schedule a follow-up or call another app. The agent's playbook supplies the selected audience and finished content.

```powershell
python -m pip install -r requirements.txt
npm ci
npm run build
python -m unittest test_api -v
$env:SIFTEMAIL_ACCOUNT = 'demo'
$env:SIFTEMAIL_API_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:SIFTEMAIL_REVIEW_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:SIFTEMAIL_DASHBOARD_PASSWORD = python -c "import secrets; print(secrets.token_hex(32))"
python -m uvicorn api:app --port 8791 --workers 1
```

Open [the campaign dashboard](http://127.0.0.1:8791/) as **operator**. Use the separate dashboard password you generated. To copy it on Windows, run `$env:SIFTEMAIL_DASHBOARD_PASSWORD | Set-Clipboard` in the same shell before starting the server. Keep the API key and reviewer key private.

On the demo account, select **Open example batch** to create a single synthetic Knoxville preview. Reopening it returns the same batch. Expand a preset to inspect recipients and messages. Search by preset, batch ID or sender. The dashboard refreshes every five seconds. Counts show each contact's current state, so a reply replaces the prior delivery status. Settings shows the account and service configuration. No dashboard action approves a send.

Open [interactive documentation](http://127.0.0.1:8791/docs) or [the contract](API.md). Set environment variables directly. The sample file lists names only. Use a different pair of keys per install. Keep the review key out of agents, prompts and logs.

One process, one demo account. State disappears on restart. No provider, durable outbox, real approval verification or authenticated webhook exists yet. Do not deploy this simulation for customer traffic. Previous scripts are historical references under [the archive](../../archive/pre-api/README.md).

## Preview a saved filter

Choose **Browse saved presets**, select the folder and preset, then **Preview records**. The default sample is offline. [Connection settings](API.md#saved-record-filters) enable optional read-only DataSift previews. Records stay separate from jobs until Operator prepares and authorizes a selection.
