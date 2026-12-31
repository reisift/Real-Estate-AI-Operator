# Set up SiftFTM

Collect current county filings and bring verified records into DataSift, where they can match a saved preset.

[How SiftFTM fits into SiftOS (AI Operator)](SIFTOS.md) covers the workflow, responsibilities and a first test.

How the app works is [`START_HERE.md`](START_HERE.md). This page is the order.

The app is its own Fly app and its own Supabase project. It is not a process on the employee app. The county script stays on the machine that can open the county site. Fly serves the page. It does not scrape.

Copy this folder into its own git repo when you want it separate. Leave it at `SiftStack/apps/SiftFTM` when you want one repo. Either way, deploy from this folder. DataSift is `clients/datasift_account.py` in this folder.

## 1. Install and start

From this folder:

```bash
npm install
npm run dev
```

| Process | Address |
|---|---|
| The page | http://localhost:5174 |
| The API | http://localhost:8788 |

Leave that terminal open. With no Supabase keys yet, runs sit in `server-data/` and the page still opens. Those localhost addresses are only for this step.

## 2. Supabase

Create a new Supabase project, then run [`supabase/siftftm.sql`](supabase/siftftm.sql) on it.

1. Open that project. Project Settings, API keys.
2. Copy the secret key. It starts with `sb_secret_`. The legacy one starts with `eyJ`. Do not use the publishable key.
3. Paste `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` into `.env`.
4. Restart `npm run dev`.

Do not commit `.env`. Do not paste the key into chat. Supabase stores the runs. It is not the address agents call.

## 3. The county machine

Copy [`.env.example`](.env.example).

`DATASIFT_API_KEY` is the Open API key. That is where the rows go.

Captcha and a rotating proxy are only for a county site that blocks the office IP. Which screen the key is copied from is [`guides/accounts.md`](guides/accounts.md). A county login is only for a document the public page will not show.

`SIFTFTM_URL` is where the finished run is posted.

- While `npm run dev` is running on this computer: `http://localhost:8788`
- After step 4: `https://<your-app>.fly.dev`

The host changes with the Fly name.

A county script shapes the rows. `src/account_save.py` writes them into the DataSift account. That is the setup.

## 4. Fly

Last. `fly.toml` starts as `app = "your-siftftm"` and the volume is `ftm_data`. Create that volume in the same region before the first deploy. Do not reuse someone else's app name.

Put the same two Supabase secrets on the Fly app. Set `SIFTFTM_URL` on the county machine to `https://<that-name>.fly.dev`.

`fly deploy` from this folder. The image is the page. It does not include a browser.

## After the core is up

Nothing else is required for a county script to land rows in DataSift.

A webhook, if you want an agent told when an upload finishes, is on Settings. The POST carries the list, how many records, and how many were added. The agent then checks the DataSift account.

Dropbox photos, if a county has no site, are also on Settings. Create the folders and key, then review the [optional inbox helper](skill/SKILL.md). Operator has no assigned inbox client yet.
