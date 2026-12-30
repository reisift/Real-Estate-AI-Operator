# SiftEmail

Cold email campaigns through Instantly. One-off email stays Gmail. A person approves a launch (`campaign.py launch --yes`).

Build path: [`guides/HOW_TO_CREATE_AN_APP.md`](../../../guides/HOW_TO_CREATE_AN_APP.md). This app still needs `API.md` and `clients/siftemail.py`. Copy that client into the employee repo `clients/` folder before an employee can call it. Prefer moving this app to its own project folder and adding that folder to the workspace.

The API has to take work in (a preset, record ids, or a webhook) and send status and replies back out. Every outcome lands on the DataSift record: a note, a tag, a status, or the DNC list. A person approves a launch. One-off email stays Gmail.

This folder is the app. It is not cleaned up yet. The jobs still run from the old agent brain, and the state folder is `output/cold_email`.
