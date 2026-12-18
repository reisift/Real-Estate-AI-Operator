# How to create a new skill

A **skill** is one job an employee can do (look up a record, run the morning lead report). This page builds the skill. It does not put it on an employee. When it exists and the A/B test has routed it, add it with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md).

If “agent vs skill vs script vs app” is fuzzy, read [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md) first.

Two reference builds to copy:

| Skill | Owner | Shape |
|---|---|---|
| `Skills/datasift-record-lookup` | Diggs | **On demand.** Operator asks, agent calls the tool, model summarizes the result. |
| `Skills/lead-management-kpi-qa` | Roma | **Scheduled report.** Script does all the math and renders the dashboard; the model only writes a short summary on top. Runs every morning. |

Easiest way: describe the job to your AI and say "Create a new skill for `<employee>` following guides/HOW_TO_CREATE_A_SKILL.md." This page is what it follows, and what you check its work against.

---

## The pieces

| Piece | Where | Job |
|---|---|---|
| `SKILL.md` | `Skills/<category>/<skill>/SKILL.md` | When to use it, inputs, secrets, reply format, rules. Injected into the owner's system prompt. Frontmatter gets the `model:` block in step 6. Categories: see `Skills/README.md`. |
| Script | `Skills/<category>/<skill>/scripts/*.py` | Does the work. Plain function the adapter calls + a CLI for testing. |
| Config (optional) | `Skills/<category>/<skill>/config.json` | Thresholds and name overrides. **No account IDs**: resolve names from the API at run time so it works on any account. |
| A/B cases | `Skills/<category>/<skill>/ab_cases.yaml` | Test prompts + quality checks for picking the model. |
| Tool adapter | `app/skills.py` → `_ADAPTERS` | Turns the skill into a tool the agent can call. |

Shared API code (DataSift client, throttling) lives in `clients/`, never inside a skill.

**DataSift-first:** for market, comps, lists, pipelines, and reports, the script’s primary source is the DataSift API. Other vendors (Zillow, scrapers, …) are optional — name them in `SKILL.md`, skip cleanly when the key is missing, and never require them for the happy path.

A catalog writeup in `SiftStack/skills/` is not a skill until it is ported into `Skills/`, A/B tested, and added to an agent.

---

## Step by step

### 1. Pick the owner

One agent per skill. Check `TEAM.md` for who does what. If the job doesn't fit anyone, that's a new employee: [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md).

### 2. Write the script

`Skills/<skill>/scripts/<name>.py`:

- Expose one function that returns a JSON-serializable dict (`build_dossier(address)`, `run_safely()`).
- Keep a CLI (`argparse`) so you can run it without chat.
- Read keys from the environment (`DATASIFT_API_KEY`, ...). Never hardcode or print them.
- DataSift: use `clients/datasift_account.py`, read [`reference/datasift-api.md`](../reference/datasift-api.md), and check https://developers.datasift.ai/ before adding a call. Don't invent endpoints.
- **If the job is counting and rules** (reports, audits, KPIs): do all of it in the script, including rendering the final dashboard. The model should never retype a number.
- On API/auth failure, return a clear failure result instead of raising, so the agent can say "it didn't run" honestly.
- A second file in `scripts/` is imported by name (`from insights import ...`). The gateway loader puts that folder on the path while the script loads, same as `python script.py`. Don't add the folder to `sys.path` yourself.
- Don't name a script after a Python standard library module, or after a file in `clients/`. `import json` and `import throttle` would hit your file instead.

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

`Skills/<category>/<skill>/ab_cases.yaml`:

```yaml
agent: diggs                      # the owner
tool: my_skill
task_type: Look up / summarize structured data   # from the table in reference/models.md
baseline: anthropic:claude-sonnet-5-5
candidates:
  - openrouter:<the Artificial Analysis pick>    # steps in reference/models.md
  - openrouter:<challenger from a different model family>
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

Check [Artificial Analysis](https://artificialanalysis.ai/leaderboards/models) live for the task type in [`reference/models.md`](../reference/models.md). Verify exact IDs, tool support and provider eligibility on [OpenRouter](https://openrouter.ai/api/v1/models). Include the eligible current primary, the top qualifying model and a different model family when available. The runtime requires `data_collection: deny` and `require_parameters: true`.

### 6. A/B test and route it

```powershell
python scripts/ab_test_skill.py <skill>                          # report only, to look first
python scripts/ab_test_skill.py <skill> --apply                  # route it
python scripts/ab_test_skill.py <skill> --apply --tool-cache     # slow skills: reuse the tool result across reruns
```

- Needs `ANTHROPIC_API_KEY` and `OPENROUTER_API_KEY` in `.env`.
- Every model answers from the same cached tool result. A Sonnet rescue counts as a failed candidate attempt. Pick the cheapest model that matches Sonnet 5.5 and passes every critical check. Keep `anthropic:claude-sonnet-5-5` as the fallback, and as the primary if none qualify.
- `--apply` writes `model.primary` / `model.fallback` and a savings comment into `SKILL.md`, logs one row in `reference/models.md`, updates the savings table in `reference/cost-savings.md`, and **deletes its scratch files**. Everything temporary lives in one gitignored folder, `ab-testing/`. A report-only run or a refused `--apply` leaves the report there so you can read the failures.
- `--apply` refuses if Claude itself fails the checks (fix the prompt or the checks) or a candidate never actually answered (usually a bad/expired OpenRouter key: the log shows `401`).

### 7. Secrets

New env var? Add it to `.env.example`, [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md), and Fly without printing it:

```powershell
# Windows
Select-String -Path .env -Pattern '^MY_NEW_KEY=' | ForEach-Object { $_.Line } | fly secrets import -a <your-app>
```

```bash
# Mac
grep '^MY_NEW_KEY=' .env | fly secrets import -a <your-app>
```

### 8. Add it to the employee

[`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). The install script refuses a skill that skipped step 6.

---

## Checklist

- [ ] Script works from the CLI
- [ ] `SKILL.md` covers inputs, secrets, reply format, rules (frontmatter is valid YAML)
- [ ] Adapter registered in `app/skills.py`
- [ ] `ab_cases.yaml` written; `ab_test_skill.py --apply` routed it (row in `reference/models.md`)
- [ ] New secrets in `.env.example`, `guides/API_KEYS_AND_SECRETS.md`, Fly
- [ ] Added to the owner with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md)
