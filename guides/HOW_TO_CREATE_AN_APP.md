# How to create an app

Use the [shared React dashboard](../templates/app-web/README.md) for browser apps. Maintain one design and build each app independently.

## Explain the app before setup

Write [SIFTOS.md](../templates/app/SIFTOS.md) in the app folder and link it near the top of the README and setup guide. Show one operator request from the playbook through the responsible human or agent to the app and back. Include what counts as a verified result and where the workflow must stop today. Keep this explanation usable when someone copies the app folder out of the repo.

## Backend standard

Use Python FastAPI for new services. Start with [the runnable template](../templates/app/START_HERE.md). Declare typed requests and responses. Keep the generated /docs and /openapi.json consistent with API.md, which explains permissions, retries and business rules. Test a copy containing only the app folder. Frontends may use React. Preserve existing clients when migrating older servers.

The playbook selects the strategy. Agents call shared skills and pass a bounded request through a client. An app runs only the assigned operation and returns a result. It can use its own browser worker, model or provider. Never import a sibling app, a catalog skill or SiftStack/src. Give each app its own settings, credentials and storage. Keep cross-app decisions, schedules, later steps and approval checks in Operator. The [business setup worksheet](../templates/business-playbook.md) shows how to compose separate playbooks.

An **app** is one function an employee can call: send a text, queue a deep prospect, pull a county list. It is its own machine, usually its own Fly app. It is not a skill.

If agent vs skill vs script vs app is fuzzy, read [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md) first.

Start from [`templates/app/`](../templates/app/). Catalog examples live in [`SiftStack/apps/`](../SiftStack/apps/START_HERE.md).

Easiest way: tell your AI "Create an app that … following `guides/HOW_TO_CREATE_AN_APP.md`." This page is what it follows. The checklist at the end is what you check.

---

## Where the app lives

Two places work. Prefer the first.

| Place | When |
|---|---|
| **Its own project folder** (recommended) | New folder, its own git repo. Add that folder to the same workspace as this employee repo so the AI can see both. SiftPhone already works this way: copy the folder out, do not commit the phone inside the employee repo. |
| **Inside this repo** | `SiftStack/apps/<App>/` is fine for a small catalog example. The employee Fly image does **not** copy `SiftStack/`, so the agents still cannot import files from that folder at runtime. |

Either way, the employees only call the app through a Python client that lives in **this** repo's `clients/` folder.

```text
App project                         Employee repo
  API.md                              clients/<app>.py     ← copy of the app client
  clients/<app>.py                    Skills/.../scripts/  ← skill imports that client
  START_HERE.md                       .env  <APP>_URL + <APP>_API_KEY
```

If the app is a separate project and you skip the copy, Discord employees cannot call it. The Fly employee app does not have the other project's files.

---

## Required files

Every new app ships these before an agent is wired to it:

| File | Job |
|---|---|
| `START_HERE.md` | One-sentence function. Setup order. Where the client gets copied. |
| `API.md` | The contract: auth, routes, job ids, webhooks, errors. A person, Claude, or a later DataSift agent integrates from this file alone. |
| `clients/<app>.py` | Python the employees call. One function per route the agent needs. CLI for testing without Discord. |
| `.env.example` | `<APP>_URL` and `<APP>_API_KEY`. Never commit `.env`. |

`API.md` is the source of truth. The client matches `API.md`. If a route changes, both files change in the same edit.

The [shared marketing workflow](../playbooks/README.md#marketing-across-apps) defines how to use presets. The playbook chooses the strategy and passes the inputs to existing skills. The app may receive the preset ID for tracking, but it cannot pick the audience, expand a batch or approve an action. DataSift remains the record of the work.

---

## The client

The client lives in the app project first: `clients/<app>.py`.

Then copy that same file into the employee repo:

```text
clients/<app>.py
```

That is the agents' client folder. Skills import it the same way they import `datasift_account`:

```python
import siftsms
```

`app/skills.py` already puts `clients/` on `sys.path`.

Client rules, same shape as `clients/datasift_account.py`:

- URL and key from the environment. Never print the key.
- One function per agent-facing route.
- Return a dict. Failures come back as data, not `sys.exit`.
- A send or other write stays preview until the operator approves (`commit=False` until yes).
- CLI: `python clients/<app>.py health`
- Stdlib only if you can. No work at import time.

When the app client changes, copy it into the employee `clients/` folder again. A skill that imported the old file keeps the old contract until you do.

Add `<APP>_URL` and `<APP>_API_KEY` to the employee `.env.example` and [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md). Put the same names on Fly when the employees run in the cloud.

---

## Wire it to an employee

The app is not live on Discord until a skill calls the client.

1. App is running. `API.md` and `clients/<app>.py` exist.
2. Client is copied into the employee repo `clients/`.
3. Reuse the existing skill for each supported operation. Quinn handles Records and SiftMap presets, and the account skill handles shared reads. If an app operation has no suitable tool, follow [the skill guide](HOW_TO_CREATE_A_SKILL.md) to add just that capability. A skill imports the employee client.
4. For a new or changed skill, follow the A/B, `install_skill.py` and `assignments.py accept` steps with the operator’s authorization.
5. A playbook names the skill and the app. The schedule stays on the employee.

Results go back to the agent, onto the DataSift record, or both. A PDF for a property goes on that record's Documents tab. A workbook a person asked for goes to Discord, Slack, or Google Drive.

---

## Checklist

- [ ] `SIFTOS.md` explains the user goal, responsibilities, current integration, example handoff and safe first test
- [ ] One-sentence function written at the top of `START_HERE.md`
- [ ] App lives in its own project folder (preferred) or in `SiftStack/apps/<App>/`
- [ ] `API.md` covers auth, every agent route, webhooks, job ids, and errors
- [ ] `clients/<app>.py` matches `API.md`, reads env, returns dicts, has a CLI
- [ ] Client copied into the employee repo `clients/<app>.py`
- [ ] `<APP>_URL` and `<APP>_API_KEY` on the app `.env.example` and the employee `.env.example`
- [ ] Existing skills checked first. Each new operation has one owner and its client, tests and installation evidence.
- [ ] Playbook names the skill and the app; the app still does not own the schedule
- [ ] App tests cover explicit health, safe errors, unknown outcomes, repeated callbacks and expired or revoked approvals. Test the starter with `python -m unittest discover -s templates/app/tests` from the Operator root.
- [ ] `ruff check .` and `python scripts/check.py` pass in the employee repo
