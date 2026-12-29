# Set up SiftDeep

How the app works is [`START_HERE.md`](START_HERE.md). This page is the order.

The app is its own Fly app and its own Supabase project. It is not a process on the employee app, and it is not SiftFTM. The worker stays on the machine that can open a county site. Fly serves the page. Supabase stores the queue.

## 1. Install and start

From this folder:

```bash
npm install
npm run dev
```

| Process | Address |
|---|---|
| The page | http://localhost:5175 |
| The API | http://localhost:8789 |

Leave that terminal open. With no Supabase keys yet, jobs sit in `server-data/jobs.json` and the page still opens. Those localhost addresses are only for this step.

## 2. Supabase

Create a new Supabase project, then run [`supabase/siftdeep.sql`](supabase/siftdeep.sql) on it.

1. Open that project. Project Settings, API keys.
2. Copy the secret key. It starts with `sb_secret_`. The legacy one starts with `eyJ`. Do not use the publishable key.
3. Paste `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` into `.env`.
4. Restart `npm run dev`. `/api/health` says `"store": "supabase"`.

Do not commit `.env`. Do not paste the key into chat.

## 3. The worker machine

Copy [`.env.example`](.env.example).

`DATASIFT_API_KEY` is the Open API key for the account that already has the address.

`SIFTDEEP_URL` is the page the worker calls.

- While `npm run dev` is running on this computer: `http://localhost:8789`
- After step 4: `https://<your-app>.fly.dev`

Create an agent key on the page. Copy it once into `.env` as `SIFTDEEP_API_KEY`.

## 4. Fly

Last. `fly.toml` starts as `app = "your-siftdeep"` and the volume is `deep_data`. Create that volume in the same region before the first deploy. Do not reuse someone else's app name.

Put the same two Supabase secrets on the Fly app. Set `SIFTDEEP_URL` on the worker machine to `https://<that-name>.fly.dev`.

`fly deploy` from this folder. The image is the page. It does not open the county site.
