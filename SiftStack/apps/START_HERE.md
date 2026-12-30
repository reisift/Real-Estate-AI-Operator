# Apps

An app is one function an employee can call. It is its own machine. It is not a skill.

Build a new app with [`guides/HOW_TO_CREATE_AN_APP.md`](../../guides/HOW_TO_CREATE_AN_APP.md). Start from [`templates/app/`](../../templates/app/).

## Where to put it

Prefer a **new project folder** with its own git repo. Add that folder to the same workspace as the employee repo so the AI can see both. Keeping the app inside this repo under `SiftStack/apps/` is allowed. The employee Fly image does not copy `SiftStack/`, so that choice does not change the next step.

## The client has to land in the agents' client folder

Every app ships:

1. `API.md` — the contract
2. `clients/<app>.py` — the Python client

Then **copy** `clients/<app>.py` into the employee repo:

```text
clients/<app>.py
```

That is the folder Atlas, Diggs, Reed, Roma, and Quinn actually import. A skill calls the app through that client. If the app lives in a separate project and you skip the copy, the employees cannot call it.

When the app API changes, update `API.md` and the client, then copy the client into the employee `clients/` folder again.

## Catalog apps in this folder

| App | Setup | API | Client in employee `clients/` |
|---|---|---|---|
| SiftPhone | [`SiftPhone/SETUP.md`](SiftPhone/SETUP.md) | still being written | missing |
| SiftFTM | [`SiftFTM/SETUP.md`](SiftFTM/SETUP.md) | [`SiftFTM/API.md`](SiftFTM/API.md) | missing |
| SiftDeep | [`SiftDeep/SETUP.md`](SiftDeep/SETUP.md) | [`SiftDeep/API.md`](SiftDeep/API.md) | missing |
| SiftSMS | [`SiftSMS/START_HERE.md`](SiftSMS/START_HERE.md) | missing | missing |
| SiftEmail | [`SiftEmail/START_HERE.md`](SiftEmail/START_HERE.md) | missing | missing |

A person still approves a send. The playbook names the app. The app does not own the schedule.
