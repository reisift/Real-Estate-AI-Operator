# Contributing

This file is for the class repo, `reisift/AI-Operator`. A student's own copy follows [`guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md): they push their `main`, and that deploys their Fly app when `FLY_API_TOKEN` and `FLY_APP_NAME` are set.

Read `AGENTS.md` and `guides/HOW_THE_PIECES_FIT.md` before changing architecture. Skills are DataSift-first. Optional vendor APIs are opt-in in `SKILL.md`. A new app follows `guides/HOW_TO_CREATE_AN_APP.md`.

`SiftStack/` is in this repo for students to read. A catalog skill is live only after it is ported into `Skills/`, given `model.primary` by `scripts/ab_test_skill.py --apply`, and installed with `scripts/install_skill.py`. Port one skill at a time. Do not install a chain as a skill. `internal/` is not in this repo.

## The flow

1. Branch from `main`. One fix or one capability per branch.
2. Open a pull request. CI runs `ruff check .`, `python -m compileall -q app clients scripts Skills`, and `python scripts/check.py`. The pull request does not deploy. Run the three checks yourself first.
3. Tyler reviews and merges. A push to `main` runs the same checks, then deploys to Fly when `FLY_API_TOKEN` and `FLY_APP_NAME` are set on the repo. With no token, the deploy job is skipped and the checks still run.

Do not push to `main` of this repo. Open a pull request. Branch protection is the GitHub setting that enforces that, and it is turned on with the steps in the auto-deploy guide.

A student copy picks up a merged change when they run `git pull upstream main` and push their own repo.

## Adding, moving, or removing a skill

Follow `guides/HOW_TO_CREATE_A_SKILL.md`, then `guides/HOW_TO_ADD_A_SKILL.md`. Moving one is `guides/HOW_TO_MOVE_A_SKILL.md`. Taking one off an employee is `guides/HOW_TO_REMOVE_A_SKILL.md`. A pull request that adds or changes a skill carries:

- the skill folder in `Skills/<category>/<skill>/`, its adapter in `app/skills.py`, and the installed copy made by `scripts/install_skill.py` (never copied by hand: `check.py` compares the two byte for byte);
- `ab_cases.yaml` and the result of `scripts/ab_test_skill.py` in the description, so the model choice in the frontmatter has evidence;
- an offline test named in `reference/skill-tests.yaml`, and the `reference/assignments.lock` that `scripts/assignments.py accept` writes;
- the guides and `TEAM.md` updated when what an agent can do changes.

In skill scripts: no work at import time (no `.env` loading, no folders created), errors returned as data instead of `sys.exit` (it escapes the runner and stops the dispatcher), keys read from the environment only, and account-specific names (boards, columns, people) in the skill's `config.json`. Anything that runs for minutes goes on the bus as a task, not inside a chat turn. DataSift calls go through `clients/` so they share one throttle.

## Data

- Phone numbers never appear in chat or in a model's context. Tool results pass through `app/privacy.py`, which keeps the last four digits.
- Every OpenRouter call opts out of data collection (`provider.data_collection: deny`).
- No real people's data in the repo: no call notes, transcripts, screenshots, exports, or records from a live account. Examples and tests use made-up names, addresses, and 555 numbers.
- Keys live in `.env` (never committed) or Fly secrets, never in a skill folder or a commit.

## License

MIT (`LICENSE`). Code brought in from another project keeps its own notice.
