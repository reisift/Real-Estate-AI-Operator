---
name: siftftm
description: >
  Call a SiftFTM app the user already runs. Use when they say a spreadsheet,
  courthouse photos, or PDFs are in Dropbox, or they want this agent to
  tell SiftFTM to look at a county and a list. One check. No timer. Do not use
  this for a county scraper. A scraper writes rows into DataSift on its own.
---

# SiftFTM

This folder is the skill. It lives in the SiftFTM app so anyone with that app can put it on an agent. Claude desktop, Cursor, or another agent. It is not installed on a particular employee.

The API is [`../API.md`](../API.md). This skill makes one call: `POST /api/inbox/check`.

## Add it to an agent

1. On the SiftFTM page, open Settings and create a key. Copy it once. The page will not show it again.
2. Copy this `skill` folder onto the agent. The folder name can stay `siftftm`.
   - Claude desktop on Windows: `%USERPROFILE%\.claude\skills\siftftm\`
   - Claude desktop on Mac: `~/.claude/skills/siftftm/`
   - Any other agent: the folder where that agent reads skills. Point it at this `SKILL.md`.
3. In the copied folder, copy `.env.example` to `.env` and fill the two lines. `SIFTFTM_URL` is the Fly app. The name is whatever you gave it, so the host will not stay `localhost`.

```
SIFTFTM_URL=https://your-siftftm.fly.dev
SIFTFTM_API_KEY=the key from Settings
```

Replace `your-siftftm` with the Fly app name. `http://localhost:8788` works only while `npm run dev` is running on this computer. Supabase stores the runs. Do not put a `supabase.co` URL here. Do not put the key in chat. Do not commit `.env`.

4. Restart the agent so it picks up the skill.

## When to run it

Someone says a file is in Dropbox for a county and a list. Ask which county and which list if they did not say. Then run the check once.

A csv, tsv, or xlsx is a sheet. A Google Sheet is downloaded as one of those and dropped in the folder. This check does not read Google itself. From the SiftFTM folder, after they confirm the county and the list:

```
python src/sheet_drop.py --county Knox --list Probate
python src/sheet_drop.py --county Knox --list Probate --commit
```

The first command writes nothing. `--commit` saves the rows the same way a county pull does. Photos and PDFs are named and not read.

Do not run it on a timer. Do not run it because a county scraper finished. That upload is already on the SiftFTM runs page.

## Run it

From this folder:

```
python scripts/check.py --county Knox --list Probate
```

The script prints JSON and does not print the key.

| `ok` | What you say |
|---|---|
| true | The folder path and how many files. Name each file and whether it is a sheet or an image. A sheet is processed with `src/sheet_drop.py` from the SiftFTM folder. An image is not read. |
| false | The `error` text. A 401 means the key is missing or was replaced. A 404 means that county and list are not on Settings. |

## Rules

- One county, one list, one request.
- The list has to be one already saved on Settings. Do not invent a list.
- Dropbox is optional. If they have not set it up, say so and stop.
- Do not create a key, change the webhook, or create folders. That is the Settings page.
