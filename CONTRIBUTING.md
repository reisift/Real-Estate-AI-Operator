# Contributing

main is live: every push to it deploys the team to Fly, and every student copy picks up what lands there on its next pull. So every change, from anyone, goes in through a pull request.

Read `AGENTS.md` and `guides/HOW_THE_PIECES_FIT.md` before changing architecture. Skills are DataSift-first (optional vendor APIs are opt-in in `SKILL.md`). The full skill catalog stays local — promote one skill at a time via PR.

## The flow

1. Branch from main. One fix or one capability per branch.
2. Open a pull request. CI runs `ruff check .`, `python -m compileall -q app clients scripts Skills` and `python scripts/check.py`; all three pass before review. Run them yourself first.
3. Tyler reviews and merges. Merging deploys.

Nobody pushes to main directly, people or bots. Branch protection on main requires a pull request and the check job.

## Adding or moving a skill

Follow guides/HOW_TO_ADD_A_SKILL.md. A pull request that adds or changes a skill carries:

- the skill folder in `Skills/<skill>/`, its adapter in `app/skills.py`, and the installed copy made by `scripts/install_skill.py` (never copied by hand: check.py compares the two byte for byte);
- `ab_cases.yaml` and the result of `scripts/ab_test_skill.py` in the description, so the model choice in the frontmatter has evidence;
- the guides and TEAM.md updated when what an agent can do changes.

In skill scripts: no work at import time (no `.env` loading, no folders created), errors returned as data instead of `sys.exit` (it escapes the runner and stops the dispatcher), keys read from the environment only, and account-specific names (boards, columns, people) in the skill's `config.json`. Anything that runs for minutes goes on the bus as a task, not inside a chat turn. DataSift calls go through `clients/` so they share one throttle.

## Data

- Phone numbers never appear in chat or in a model's context. Tool results pass through `app/privacy.py`, which keeps the last four digits.
- Every OpenRouter call opts out of data collection (`provider.data_collection: deny`).
- No real people's data in the repo: no call notes, transcripts, screenshots, exports or records from a live account. Examples and tests use made-up names, addresses and 555 numbers.
- Keys live in `.env` (never committed) or Fly secrets, never in a skill folder or a commit.

## License

MIT (LICENSE). Code brought in from another project keeps its own notice.
