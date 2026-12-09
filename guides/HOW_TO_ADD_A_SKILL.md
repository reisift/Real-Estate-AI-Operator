# How to create a skill and add it to an agent

A **skill** is one job an employee can do (look up a record, run the morning lead report). Each skill belongs to exactly one agent. This is the whole path from idea to "it's live in chat", in order. Don't skip steps: the install script refuses a skill that hasn't been through step 6.

If “agent vs skill vs script vs app” is fuzzy, read [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md) first.

Two reference builds to copy:

| Skill | Owner | Shape |
|---|---|---|
| `Skills/datasift-record-lookup` | Diggs | **On demand.** Operator asks, agent calls the tool, model summarizes the result. |
| `Skills/lead-management-kpi-qa` | Roma | **Scheduled report.** Script does all the math and renders the dashboard; the model only writes a short summary on top. Runs every morning. |

Easiest way: describe the job to your AI and say "Build this as a new skill for `<employee>` following guides/HOW_TO_ADD_A_SKILL.md." This page is what it follows, and what you check its work against.

---

## The pieces

| Piece | Where | Job |
|---|---|---|
| `SKILL.md` | `Skills/<skill>/SKILL.md` | When to use it, inputs, secrets, reply format, rules. Injected into the owner's system prompt. Frontmatter gets the `model:` block in step 6. |
| Script | `Skills/<skill>/scripts/*.py` | Does the work. Plain function the adapter calls + a CLI for testing. |
| Config (optional) | `Skills/<skill>/config.json` | Thresholds and name overrides. **No account IDs**: resolve names from the API at run time so it works on any account. |
| A/B cases | `Skills/<skill>/ab_cases.yaml` | Test prompts + quality checks for picking the model. |
| Tool adapter | `app/skills.py` → `_ADAPTERS` | Turns the skill into a tool the agent can call. |
| Installed copy | `agents/<owner>/.claude/skills/<skill>/` | Made by `install_skill.py`. Only installed + routed skills reach the agent. |
| Schedule (optional) | `agents/<owner>/agent.yaml` → `schedules:` | Runs the skill on its own at a time of day. |

Shared API code (DataSift client, throttling) lives in `clients/`, never inside a skill.

**DataSift-first:** for market, comps, lists, pipelines, and reports, the script’s primary source is the DataSift API. Other vendors (Zillow, scrapers, …) are optional — name them in `SKILL.md`, skip cleanly when the key is missing, and never require them for the happy path.

---

## Step by step

### 1. Pick the owner

One agent per skill. Check `TEAM.md` for who does what. If the job doesn't fit anyone, that's a new employee: [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md).

### 2. Write the script

`Skills/<skill>/scripts/<name>.py`:

- Expose one function that returns a JSON-serializable dict (`build_dossier(address)`, `run_safely()`).
- Keep a CLI (`argparse`) so you can run it without chat.
- Read keys from the environment (`DATASIFT_API_KEY`, ...). Never hardcode or print them.
- DataSift: use `clients/datasift_crm.py`, read [`reference/datasift-api.md`](../reference/datasift-api.md), and check https://developers.datasift.ai/ before adding a call. Don't invent endpoints.
- **If the job is counting and rules** (reports, audits, KPIs): do all of it in the script, including rendering the final dashboard. The model should never retype a number.
- On API/auth failure, return a clear failure result instead of raising, so the agent can say "it didn't run" honestly.

Test it: `python Skills/<skill>/scripts/<name>.py ...`

### 3. Write `SKILL.md`

```markdown
---
name: my-skill
description: "One sentence: what it does and when to use it. Quote it if it contains a colon."
---
# My Skill
- Inputs, required secrets, how to run (tool name + CLI), reply format, rules (read-only? limits?).
```

Leave the `model:` block out; step 6 writes it.

### 4. Add the tool adapter

In `app/skills.py`, write a function that returns a `Tool` and register it in `_ADAPTERS` under the skill folder name:

```python
def _my_skill(agent: Agent) -> Tool:
    script = agent.skills_dir / "my-skill" / "scripts" / "my_script.py"

    def run(args: dict) -> dict:
        return _load_module(script).do_the_thing(args["address"])

    return Tool(
        name="my_skill",
        skill="my-skill",
        schema={
            "name": "my_skill",
            "description": "What it does, in words the model will act on.",
            "input_schema": {"type": "object", "properties": {"address": {"type": "string"}}, "required": ["address"]},
        },
        run=run,
    )

_ADAPTERS = {..., "my-skill": _my_skill}
```

Extras a tool result can carry (see `_lead_kpi_qa`):

- `_attach_text`: posted **verbatim** under the agent's reply (dashboards, tables).
- `_attach_files`: `[{"name": "x.csv", "content": "..."}]`, uploaded to the chat (Discord or Slack).
- Neither is shown to the model, so keep what the model sees small: counts and top items, not raw lists.

### 5. Write the A/B cases

`Skills/<skill>/ab_cases.yaml`:

```yaml
agent: diggs                      # the owner
tool: my_skill
task_type: Look up / summarize structured data   # from the table in reference/models.md
baseline: anthropic:claude-sonnet-4-6
candidates:
  - openrouter:<the Artificial Analysis pick>    # steps in reference/models.md
cases:
  - name: normal request
    prompt: look up 110 Hawkins Rd
    expect_found: true            # or expect_ok: true for report skills
    checks:
      - tool_called
      - { mentions_field: owner.name }
      - no_invented_phones
      - no_invented_uuids
      - no_invented_numbers       # every number in the reply must be in the tool result
      - { max_chars: 1900 }
  - name: scheduled run           # for scheduled skills, test the path that actually runs
    mode: scheduled
    expect_ok: true
    checks: [tool_called, no_invented_numbers, { max_chars: 900 }]
```

Picking the candidate (full steps in [`reference/models.md`](../reference/models.md)): decide the task type, take the minimum Intelligence Index for it, keep models OpenRouter serves with tool support, rank by intelligence per dollar on https://artificialanalysis.ai/leaderboards/models. Check it live, not from memory.

### 6. A/B test and route it

```powershell
python scripts/ab_test_skill.py <skill>                          # report only, to look first
python scripts/ab_test_skill.py <skill> --apply                  # route it
python scripts/ab_test_skill.py <skill> --apply --tool-cache     # slow skills: reuse the tool result across reruns
```

- Needs `ANTHROPIC_API_KEY` and `OPENROUTER_API_KEY` in `.env`.
- Every model answers from the same cached tool result. The cheapest model that matches Claude's pass rate wins.
- `--apply` writes `model.primary` / `model.fallback` and a savings comment into `SKILL.md`, logs one row in `reference/models.md`, updates the savings table in `reference/cost-savings.md`, and **deletes its scratch files**. Everything temporary lives in one gitignored folder, `ab-testing/`. A report-only run or a refused `--apply` leaves the report there so you can read the failures.
- `--apply` refuses if Claude itself fails the checks (fix the prompt or the checks) or a candidate never actually answered (usually a bad/expired OpenRouter key: the log shows `401`).

### 7. Install it on the agent

```powershell
python scripts/install_skill.py <skill> <owner>
```

Refuses without `ab_cases.yaml`, a `models.md` row, and `model.primary`. Never copy skill folders by hand. Rerun it after any change to `Skills/<skill>` so the installed copy matches.

### 8. Tell the agent about it

- `agents/<owner>/CLAUDE.md`: one short section. What the skill is for, when to use it, how to write the reply.
- `TEAM.md`: the **Live skills** column (and **Scheduled**, if it is).
- `agents/<owner>/agent.yaml`: `job_for_operator` and `introduction` if Hello World should mention it.
- [`AGENTS.md`](../AGENTS.md) → **What exists right now** table, if it's a headline capability.

Never give an agent a capability in its docs that it doesn't actually have.

### 9. Schedule it (optional)

To have it run on its own at a time of day: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md).

### 10. Secrets

New env var? Add it to `.env.example`, [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md), and Fly without printing it:

```powershell
# Windows
Select-String -Path .env -Pattern '^MY_NEW_KEY=' | ForEach-Object { $_.Line } | fly secrets import -a <your-app>
```

```bash
# Mac
grep '^MY_NEW_KEY=' .env | fly secrets import -a <your-app>
```

### 11. Deploy and prove it

Run the same checks GitHub runs (`ruff check .` and `python scripts/check.py`), then commit and `git push`. With [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md) that deploys too. Without it:

```text
fly deploy --ha=false -a <your-app>
curl https://<your-app>.fly.dev/health     # tool listed under the owner; schedule listed
```

- Ask for it in the owner's channel.
- Scheduled: force a run now ([`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md) → step 3).

Running only on your computer? Skip the Fly lines: restart `python -m app.gateway` and test in chat.

---

## Moving a skill to another employee

[`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md).

## Checklist

- [ ] Script works from the CLI
- [ ] `SKILL.md` covers inputs, secrets, reply format, rules (frontmatter is valid YAML)
- [ ] Adapter registered in `app/skills.py`
- [ ] `ab_cases.yaml` written; `ab_test_skill.py --apply` routed it (row in `reference/models.md`)
- [ ] Installed with `scripts/install_skill.py`
- [ ] Owner's `CLAUDE.md`, `TEAM.md`, intro, and `AGENTS.md` table (if headline) updated
- [ ] Scheduled (if needed) and force-run once
- [ ] New secrets in `.env.example`, `guides/API_KEYS_AND_SECRETS.md`, Fly
- [ ] `ruff check .` and `python scripts/check.py` pass
- [ ] Pushed (GitHub check green), deployed; `/health` shows it; tested in chat
