# SiftStack

The skill catalog for this team. It is not a second product, and it does not run on its own.

The point of a skill here is to teach an operator to run deals inside DataSift, and to show an integration DataSift can sit next to (Twilio for a text they approve, Gmail for one email they approve). When the API can post email and phone activity onto a record, those tools attach through the activity log, and so can other tools they already use. We do not build them a Smarty account, a campaign mailer, or a shared county-notice subscription. County pulls are `apps/SiftFTM` (SiftFTM): their source, their access, then that app.

**Skills vs apps:** folders under `skills/` become jobs you install onto an agent. Folders under `apps/` are separate machines (SMS, dialer, scrapers) — not installed onto Diggs/Roma. Mental model: [`guides/HOW_THE_PIECES_FIT.md`](../guides/HOW_THE_PIECES_FIT.md).

The class path is: Hello World → test Diggs and Roma → **build one skill yourself** → then open this catalog. SiftStack is the shelf after you know how to create a skill (`guides/HOW_TO_CREATE_A_SKILL.md`) and add it to an employee (`guides/HOW_TO_ADD_A_SKILL.md`). Nothing here is installed on Atlas, Diggs, Roma, or Quinn until you port it, run the A/B test, and install it. Apps under `apps/` come after that.

Ask your AI: "Read `SiftStack/MANIFEST.md` and tell me which skill or app fits this job." A later “what to build” interview is not built yet.

## Layout

Three shelves. `playbooks/` is the strategy. `skills/` is the repository. `apps/` is the machine. `MANIFEST.md` is the index. The old skill folders are only where the files still sit.

| Shelf | What it is |
|---|---|
| Playbook | A workflow an agent runs by combining skills and apps. First to market, bulk SMS, email. One filter preset holds the records |
| Skill | One job the agent calls. Market research, skip trace, build the preset, add a row |
| `apps/SiftFTM` | SiftFTM. The first-to-market page. Follow `apps/SiftFTM/SETUP.md`. Its own Supabase project and its own Fly app |
| `apps/SiftDeep` | SiftDeep. Deep prospect, one address at a time, back onto the DataSift record. Follow `apps/SiftDeep/START_HERE.md` |
| `apps/SiftSMS` | SiftSMS. Bulk texts and one text. A person approves every send. Follow `apps/SiftSMS/START_HERE.md` |
| `apps/SiftPhone` | The phone. Copy it out and follow `apps/SiftPhone/SETUP.md`. It gets its own Supabase project and its own Fly app |

A skill's scripts live in that skill's `scripts/` folder. The county bot's example pull lives in `apps/SiftFTM/src/`. The texting machine lives in `apps/SiftSMS/`. `src/` is what is left of the old operator runtime (the Slack agent package and helpers a skill has not taken). It is not the class path.

## The rest of SiftStack

The rest of SiftStack's code and docs is carried here too, so this repo holds all of it. These folders keep SiftStack's own names, because the old runtime finds its files from this folder (`src/agents/config.py` sets its root to `SiftStack/`). None of it is the class path, and none of it runs in this repo: CI skips `SiftStack/`, and the workflows under `SiftStack/.github/` stay inert because GitHub only runs the root `.github/`.

| Folder | What it is |
|---|---|
| `src/` | The old operator runtime: the Slack agent brain (`src/agents`), the inbound engine, enrichment, deal analysis, dispo |
| `team/` | The old runtime's roster, autopilot playbook and avatars |
| `tests/`, `test_*.py` | Its tests |
| `tools/` | Its build, docs, scan, release and issue-fixer tools |
| `deploy/`, `Dockerfile`, `fly.*.toml`, `.actor/` | How SiftStack deployed its apps: one Fly app each, plus the Apify actor. Here the employees share one Fly app ([`guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md`](../guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md)) |
| `docs/` | API contracts, setup guides, lessons learned, the agent map, and SiftStack's old README and Claude guide |
| `sops/`, `deals/`, `archive/`, `extensions/` | Agent SOPs, the example lender spec, retired screenshot tooling, and the old dialer's Chrome extension (`apps/SiftPhone` is the phone now) |

## Deep prospecting

`skills/research/deep-prospecting` is the research writeup (SmartSkip, Tracerfy, Trestle, obituaries). The machine is `apps/SiftDeep`: a queue of addresses, one at a time, and the breakdown on the record's message board. `first-market-county-data` finds where a county keeps distress lists. The repeating download belongs to `apps/SiftFTM`.
