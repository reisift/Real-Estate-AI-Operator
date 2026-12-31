# Apps

Use the [shared React dashboard](../../templates/app-web/README.md) for browser apps. Maintain one design and build each app independently.

## App boundaries

New backends use Python FastAPI with /docs and /openapi.json. Each app must run from a copy of its own folder. Keep its UI, dependencies, tests, storage, credentials and any Playwright or model integration local to it. The agent uses an API client. Only the playbook links different apps. Existing SiftPhone and SiftFTM TypeScript servers remain until separately migrated.

SiftDeep has a working queue with unfinished research stages. SiftSMS and SiftEmail support synthetic simulations only. Their Python clients live in their app folders pending separate Operator integration. The [older outreach scripts](../archive/pre-api/README.md) are retired. Stop old scheduled tasks before migration.

An app is one function an employee can call. It is its own machine. It is not a skill.

Build a new app with [`guides/HOW_TO_CREATE_AN_APP.md`](../../guides/HOW_TO_CREATE_AN_APP.md). Start from [`templates/app/`](../../templates/app/).

## Where to put it

Prefer a **new project folder** with its own git repo. Add that folder to the same workspace as the employee repo so the AI can see both. Keeping the app inside this repo under `SiftStack/apps/` is allowed. The employee Fly image does not copy `SiftStack/`, so that choice does not change the next step.

## The client has to land in the agents' client folder

Each app documents its purpose and handoff in `SIFTOS.md`. For agent access, supply both files below.

1. `API.md` — the contract
2. `clients/<app>.py` — the Python client

Then **copy** `clients/<app>.py` into the employee repo:

```text
clients/<app>.py
```

That is the folder Atlas, Diggs, Reed, Roma, and Quinn actually import. A skill calls the app through that client. If the app lives in a separate project and you skip the copy, the employees cannot call it.

When the app API changes, update `API.md` and the client, then copy the client into the employee `clients/` folder again.

## Catalog apps in this folder

| App and SiftOS workflow | Setup | API | Client in employee `clients/` |
|---|---|---|---|
| [SiftPhone](SiftPhone/SIFTOS.md) | [`SiftPhone/SETUP.md`](SiftPhone/SETUP.md) | still being written | missing |
| [SiftFTM](SiftFTM/SIFTOS.md) | [`SiftFTM/SETUP.md`](SiftFTM/SETUP.md) | [`SiftFTM/API.md`](SiftFTM/API.md) | missing |
| [SiftDeep](SiftDeep/SIFTOS.md) | [`SiftDeep/SETUP.md`](SiftDeep/SETUP.md) | [`SiftDeep/API.md`](SiftDeep/API.md) | missing |
| [SiftSMS](SiftSMS/SIFTOS.md) | [`SiftSMS/START_HERE.md`](SiftSMS/START_HERE.md) | [simulation](SiftSMS/API.md) | missing |
| [SiftEmail](SiftEmail/SIFTOS.md) | [`SiftEmail/START_HERE.md`](SiftEmail/START_HERE.md) | [simulation](SiftEmail/API.md) | missing |

A person still approves a send. The playbook names the app. The app does not own the schedule.
