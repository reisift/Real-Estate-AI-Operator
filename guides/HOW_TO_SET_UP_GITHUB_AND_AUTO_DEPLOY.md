# How to set up your GitHub repo and auto-deploy

You end up with **your own private copy** of the project on GitHub. Every push runs a lint and project check. If the check passes on `main`, GitHub can deploy to your Fly app. You do this from the **GitHub website** and your **IDE** — you do not need the GitHub CLI (`gh`).

**You need:** Git installed ([git-scm.com](https://git-scm.com/downloads)), a free [GitHub](https://github.com/signup) account, and this folder already open in VS Code, Cursor, or Claude Code.

About 10 minutes. Easiest: tell your AI "Set up my GitHub repo and auto-deploy following guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md."

---

## 1. Create a private repo on GitHub

1. Go to [github.com/new](https://github.com/new).
2. **Repository name:** anything you like (for example `my-ai-team`).
3. **Private.**
4. Do **not** add a README, `.gitignore`, or license (this folder already has them).
5. **Create repository.**

Copy the repo URL, for example `https://github.com/<you>/my-ai-team.git`.

## 2. Point this folder at that repo

You originally cloned the class repo (`reisift/Real-Estate-AI-Operator`). Keep that as `upstream` for later updates, and add your repo as `origin`.

In the IDE terminal, from this project folder:

```text
git remote rename origin upstream
git remote add origin https://github.com/<you>/my-ai-team.git
git branch -M main
git push -u origin main
```

Or use the IDE: **Source Control** → remotes / publish → sign in to GitHub → push to the private repo you created.

`.gitignore` keeps `.env` out of git. Don't change that. Confirm `.env` is never listed as a file to commit.

## 3. What the GitHub Action does

Open your repo on GitHub → **Actions**. The workflow **Check and deploy** (`.github/workflows/ci.yml`) runs on every push to `main` and on every pull request:

| Job | What it does |
|---|---|
| **Lint and project check** | `ruff`, compileall, and `scripts/check.py` (skills match, schedules valid, no `.env` committed) |
| **Deploy to Fly** | Only on `main`, only if the check passed, and only after you add the Fly secret below. Until then it skips with a notice |

A green check is good. A red X: open the run, or tell your AI "the GitHub check failed, fix it."

Same check on your computer before pushing:

```text
pip install ruff
ruff check .
python scripts/check.py
```

## 4. Connect Fly (after the cloud guide)

Do this after [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) steps 1–3: Fly app created, keys already in Fly secrets. GitHub only gets a **deploy token** for that one app.

1. In a terminal (Fly CLI installed):  
   `fly tokens create deploy -a <your-app>`  
   Copy the token once. Don't paste it into chat.
2. GitHub → your repo → **Settings** → **Secrets and variables** → **Actions**:
   - **New repository secret** → name `FLY_API_TOKEN` → paste the token.
   - **Variables** tab → **New repository variable** → name `FLY_APP_NAME` → value `<your-app>` (no quotes).

## 5. Deploy by pushing

Commit and push from the IDE (or):

```text
git add -A
git commit -m "describe the change"
git push
```

Watch **Actions**. When **Deploy to Fly** is green, `https://<your-app>.fly.dev/health` was already checked. To redeploy with no code change: **Actions** → **Check and deploy** → **Run workflow**.

---

## Getting updates from the class repo

```text
git pull upstream main
git push
```

If git reports a conflict, tell your AI "resolve the merge conflict from git pull upstream main, keeping my settings."

## Good habits

- Commit after each working change so you can undo.
- Bigger changes: a branch + pull request. The check runs on the PR without deploying; merge to `main` to deploy. Prefer PRs once the class repo turns on branch protection.
- Never paste keys into code, commit messages, or GitHub. Keys live in `.env` and Fly secrets.
