# How to set up your own GitHub repo and auto-deploy

You end up with **your own private copy** of the project on GitHub. Every time you (or your AI) push a change, GitHub checks it for errors. If the checks pass and the change is on `main`, it deploys to your Fly app automatically. No more running `fly deploy` by hand.

About 10 minutes. Easiest: tell your AI "Set up my GitHub repo and auto-deploy following guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md."

**You need:** a free [GitHub](https://github.com/signup) account, and the **GitHub CLI** (`gh`):
- **Mac:** `brew install gh`, or download it from [cli.github.com](https://cli.github.com/)
- **Windows:** `winget install --id GitHub.cli`, or download it from [cli.github.com](https://cli.github.com/)

Then close and reopen the terminal and run `gh auth login` (choose GitHub.com → HTTPS → log in with a browser).

---

## 1. Make it your own repo

You cloned the shared Bootcamp repo. Point that at `upstream` (where updates come from), and create your own private repo as `origin` (where your changes go). Run these in the project folder:

```text
git remote rename origin upstream
gh repo create my-ai-team --private --source . --remote origin --push
```

Change `my-ai-team` to any name you like. Your repo is now at `https://github.com/<you>/my-ai-team`, and it's **private**, so only you can see it.

`.gitignore` keeps `.env` out of git, so your keys never go to GitHub. Don't change that.

## 2. Watch the first check run

Open your repo on GitHub → **Actions** tab. The run **Check and deploy** starts on every push to `main` and on every pull request:

| Job | What it does |
|---|---|
| **Lint and project check** | Looks for code errors (`ruff`), makes sure every file compiles, and runs `scripts/check.py`: skills installed and matching `Skills/`, schedules with valid times and time zones, no `.env` committed. |
| **Deploy to Fly** | Only on `main`, only if the check passed. It skips (with a note) until you finish step 3. |

A green check means it's good. A red X means something's wrong. Click it, read the error, or tell your AI "the GitHub check failed, fix it."

Run the same check on your computer before pushing:

```text
pip install ruff
ruff check .
python scripts/check.py
```

## 3. Connect your Fly app

Do this after [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) steps 1–3: your app is created, and your keys have been sent to Fly. Your keys stay in Fly. GitHub only gets a **deploy token**, which can deploy this one app and nothing else.

Use your Fly app name in place of `<your-app>`:

```text
fly tokens create deploy -a <your-app> | gh secret set FLY_API_TOKEN
gh variable set FLY_APP_NAME --body <your-app>
```

The first line hands the token straight to GitHub without showing it on screen. Check both are there: `gh secret list` and `gh variable list`.

## 4. Deploy by pushing

Any push to `main` now deploys:

```text
git add -A
git commit -m "describe the change"
git push
```

Then watch **Actions**. When **Deploy to Fly** goes green, it has already checked `https://<your-app>.fly.dev/health`. To redeploy without changing anything: **Actions** → **Check and deploy** → **Run workflow**.

---

## Getting updates from the Bootcamp

When the shared repo gets fixes or new skills:

```text
git pull upstream main
git push
```

The push deploys the update. If git says there's a **conflict** (you and the update changed the same lines), tell your AI "resolve the merge conflict from git pull upstream main, keeping my settings."

## Good habits

- Let your AI commit and push after each working change, so every step can be undone.
- Bigger changes: ask your AI to "push this to a new branch and open a pull request." The check runs on the pull request without deploying. Merge it on GitHub when it's green, and that deploys.
- Never paste keys into code, commit messages or GitHub. They live in `.env` (your computer) and Fly secrets (the cloud).
