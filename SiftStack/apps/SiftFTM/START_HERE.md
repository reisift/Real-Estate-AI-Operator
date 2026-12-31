# How SiftFTM works

Collect current county filings and bring verified records into DataSift, where they can match a saved preset.

[How SiftFTM fits into SiftOS (AI Operator)](SIFTOS.md) covers the workflow, responsibilities and a first test.

Build path: [`guides/HOW_TO_CREATE_AN_APP.md`](../../../guides/HOW_TO_CREATE_AN_APP.md). `API.md` is here. This app still needs `clients/siftftm.py`. Copy that client into the employee repo `clients/` folder before an employee skill calls this app. Prefer a separate project folder, added to the workspace.

The core is one path.

A county's Python script reads that county's website and shapes rows. `src/account_save.py` writes those rows into the DataSift account on `DATASIFT_API_KEY`. The same script posts the finished run to this app. The page shows the list, how many records, and how many were added.

An address already in the account is updated. It is not a second record. The owner already on that record is left alone. Tags, the message board, and custom fields come from `src/county_lists.md`. A `<county>_fields.md` file only adds a field that is true of that county.

The DataSift credential is the Open API key. No DataSift email, no password, no JWT.

## Where it runs

Fly hosts the page and the API. Supabase stores the runs. The address is `https://<your-app>.fly.dev` and it changes with the Fly name you pick.

The county script does not run on Fly. It runs on the machine that can open the county site. That machine sets `SIFTFTM_URL` to the Fly app so the finished run shows up. `http://localhost:8788` is only while `npm run dev` is running on this computer. A `supabase.co` URL is the database, not this app.

Until Supabase is connected, runs sit in `server-data/` on the machine and the page still opens.

## A county script

Start with [Add a county](ADD_COUNTY.md) and its offline test. Downloads now stay under this app in output/<state>/<county>. Older downloads outside this app are left untouched.

```text
states/<state>/<county>/<county>_county.md
states/<state>/<county>/<county>_fields.md
states/<state>/<county>/<county>_<list>.py
```

One list, one script, one call to `save_rows` in `src/account_save.py`. Liens breaking does not stop probate. Downloads are deleted by `states/keep.py`. The Python files and the two markdown files stay.

`knox_ftm_pull.py` is the old Knox join. It reads every niche's scratch and writes them together. Leave it until those niche scripts each call `save_rows` themselves. Do not add a list to it. Okaloosa probate demonstrates collection only. Add the shared save step separately for your own county. See `states/florida/okaloosa/okaloosa_probates.py`. A new county does not start by copying Knox.

## What setup looks like

The order is in [`SETUP.md`](SETUP.md).

1. `npm install` and `npm run dev`. The page is http://localhost:5174. The API is http://localhost:8788.
2. A new Supabase project, then [`supabase/siftftm.sql`](supabase/siftftm.sql). Paste `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` into `.env`.
3. Copy [`.env.example`](.env.example). `DATASIFT_API_KEY` is required. Captcha and proxy keys are only for a county site that needs them. See [`guides/accounts.md`](guides/accounts.md).
4. Its own Fly app. `fly.toml` starts as `app = "your-siftftm"`. Point `SIFTFTM_URL` at `https://<that-name>.fly.dev`.

After that, the work is the county script.

## Optional: webhook

Settings → paste a URL. When an upload is committed, this app POSTs the run. The body is `{ "event": "upload.completed", "run": { ... } }`. The run has the list, how many records, and how many were added. An agent on that URL checks the DataSift account. It does not watch the scraper.

Leave the URL blank and the run only shows on the page. A dead webhook does not drop the run.

## Optional: Dropbox

Some counties block a browser. Someone builds the rows in a spreadsheet, or downloads a Google Sheet as csv or xlsx, and drops that file in `county/list`. Photos and PDFs use the same folder when the county has no site.

On Settings, add the county and the list. **Create folders** makes the Dropbox folder. Nothing checks it on a timer. **Create key** makes an API key, shown once.

For a separate desktop integration, review the [inbox helper](skill/SKILL.md). In its private environment, set `SIFTFTM_URL` to the Fly app and `SIFTFTM_API_KEY` to the key. Tell that agent the file is in, and which county and list. It asks this app to look once.

A csv, tsv, or xlsx is then saved from this folder:

```
python src/sheet_drop.py --county Knox --list Probate
python src/sheet_drop.py --county Knox --list Probate --commit
```

The first command writes nothing. `--commit` uses `account_save.py`, the same write as a county pull. Photos and PDFs are listed and not read.

A site login, such as Tennessee public notice, is two lines in `.env` (`TNPN_EMAIL`, `TNPN_PASSWORD`). The scraper that uses them is not in this app yet.

## Not this app

Skip trace starts on a record that is already in DataSift. The FCRE skip-trace agent is the shape: DataSift's own skip, then SmartSkip, then DirectSkip, then Trestle tiers. That is a skill an agent runs. It is not a county script.

Deep prospect is [`../SiftDeep`](../SiftDeep). An agent sends it an address that is already in DataSift. It works one address at a time. When verified research is available, Operator can request approval to post it to that record.

A playbook names the DataSift setup, the agents, and the apps. An agent runs the playbook. It assigns work and calls the apps. The old first-to-market chain that cleaned a CSV before upload is not the start. The start is the row already in the account.

SiftMap is not part of the write. After the row is in DataSift, that account already shows value and equity. A later setting can refuse a row that fails a SiftMap check, such as equity under a number the operator picks. That setting is not in the app yet. A pull does not call SiftMap.

## For the AI, when building a county

1. Ask the county and the list. Do not assume Knox.
2. Read `states/<state>/<county>/<county>_county.md`. Create it if it is missing. Do not copy another county's files and rename them.
3. When the site teaches something true of this county only, append it to that file.
4. The pull calls `clear_downloads` from `states/keep.py`. Downloads go. The two markdown files stay.
5. Upload through `src/account_save.py`. A finished upload posts to `SIFTFTM_URL` when that is set.
6. Do not put a DataSift email or password in `.env`. Do not print a county password.
