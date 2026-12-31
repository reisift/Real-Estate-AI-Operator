# SiftFTM

Collect current county filings and bring verified records into DataSift, where they can match a saved preset.

[How SiftFTM fits into SiftOS (AI Operator)](SIFTOS.md) · [Set up SiftFTM](SETUP.md)

A county script reads the courthouse site. This app writes those rows into that operator's DataSift account and shows the run.

The app runs on Fly. Supabase stores the runs. The address is `https://<your-app>.fly.dev`. It changes with the Fly name. `localhost` is only while `npm run dev` is running on this computer.

## Core

1. `states/<state>/<county>/<county>_<list>.py` reads that county's site and shapes the rows.
2. `src/account_save.py` looks each street up and writes the list, the tags, the message board, and the fields into the DataSift account.
3. The script posts the finished run here. The page shows the list, how many records, and how many were added.

One list is one script and one write. If that list breaks, the others still run. `knox_ftm_pull.py` is the old Knox join that wrote every list in one run. A new county does not copy it.

That is this app. It does not skip trace, and it does not deep prospect. Those start after the row is in the account. A playbook names this app, the skip-trace skill, and the other machines. An agent runs the playbook.

## Optional

**Webhook.** On Settings, paste a URL. After a committed upload this app POSTs the run: the list, how many records, how many were added. An agent on that URL checks the DataSift account. Leave it blank and the run only shows on this page.

**Dropbox files.** A csv, tsv, or xlsx dropped in `county/list` is saved with `src/sheet_drop.py` after the county and list are confirmed. A Google Sheet is exported to one of those files first. Photos and PDFs are listed and not read. Settings creates the folders and an API key. The [optional inbox helper](skill/SKILL.md) is separate from an installed Operator integration. Nothing polls.

## Read next

| Doc | What it is |
|---|---|
| [`START_HERE.md`](START_HERE.md) | How the app works, and what setup looks like |
| [`SETUP.md`](SETUP.md) | Supabase, the page, then Fly |
| [`API.md`](API.md) | The routes |
