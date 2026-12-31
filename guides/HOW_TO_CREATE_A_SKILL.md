# How to create a new skill

A **skill** is one job an employee can do (look up a record, run the morning lead report). This page builds the skill. It does not put it on an employee. When it exists and the A/B test has routed it, add it with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md).

If “agent vs skill vs script vs app” is fuzzy, read [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md) first.

**Start from the template.** `templates/skill/` is a small working skill (a read-only tag report) with every piece below already wired: `SKILL.md`, a script, the adapter text, A/B cases and a synthetic fixture. `python scripts/test_skill_template.py` proves offline that they agree. Copy it, rename it, change the job.

Two real builds to read next to it:

| Skill | Owner | Shape |
|---|---|---|
| `Skills/research/datasift-record-lookup` | Diggs | **On demand.** Operator asks, agent calls the tool, model summarizes the result. |
| `Skills/sales/lead-management-kpi-qa` | Roma | **Scheduled report.** Script does all the math and renders the dashboard; the model only writes a short summary on top. Runs every morning. |

Easiest way: describe the job to your AI and say "Create a new skill for `<employee>` following guides/HOW_TO_CREATE_A_SKILL.md." This page is what it follows, and the checklist at the end is what you check its work against.

---

## The pieces

| Piece | Where | Job |
|---|---|---|
| `SKILL.md` | `Skills/<category>/<skill>/SKILL.md` | When to use it, inputs, secrets, reply format, rules. Injected into the owner's system prompt. Frontmatter gets the `model:` block in step 6. Categories: see `Skills/README.md`. |
| Script | `Skills/<category>/<skill>/scripts/*.py` | Does the work. Plain function the adapter calls + a CLI for testing. |
| Config (optional) | `Skills/<category>/<skill>/config.json` | Thresholds and name overrides. **No account IDs**: resolve names from the API at run time so it works on any account. |
| Resources (optional) | `Skills/<category>/<skill>/references/`, `resources/` | Tables and guides the script or runbook reads. Hashed into the manifest, so a change is noticed. |
| A/B cases | `Skills/<category>/<skill>/ab_cases.yaml` | Test prompts, the completed tool result each model answers from, and quality checks. |
| Tool adapter | `app/skills.py` → `_ADAPTERS` | Turns the skill into a tool the agent can call. |
| Offline test | `scripts/test_<skill>.py`, named in `reference/skill-tests.yaml` | Runs the script on synthetic data. An employee's copy can't be locked without it. |
| Manifest | `Skills/<category>/<skill>/skill.yaml` | Written from the code by `install_skill.py`. Never typed by hand. |

Shared API code (DataSift client, throttling) lives in `clients/`, never inside a skill.

**DataSift-first:** for market, comps, lists, pipelines, and reports, the script’s primary source is the DataSift API. Other vendors (Zillow, scrapers, …) are optional — name them in `SKILL.md`, skip cleanly when the key is missing, and never require them for the happy path.

A catalog writeup in `SiftStack/skills/` is not a skill until it is ported into `Skills/`, A/B tested, and added to an agent.

---

## Step by step

### 1. Pick the owner

Check `TEAM.md` for who does what, and `Skills/` for a skill that already does the job: an existing one can go on a second employee unchanged, with no new A/B test ([`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md)). Build it for one owner first. If the job doesn't fit anyone, that's a new employee: [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md).

### 2. Copy the template and write the script

```powershell
# Windows
Copy-Item -Recurse templates\skill Skills\<category>\<skill>
```

```bash
# Mac
cp -R templates/skill Skills/<category>/<skill>
```

Move `test_example.py.txt` to `scripts/test_<skill>.py` (step 5). Delete `fixture.json` and `adapter.py.txt` from the copy once you've used them (step 4). Rename `scripts/tag_report.py`. In the script:

- Expose one function that returns a JSON-serializable dict (`build_dossier(address)`, `run_safely()`).
- Keep a CLI (`argparse`) so you can run it without chat.
- Read keys from the environment (`DATASIFT_API_KEY`, ...). Never hardcode or print them.
- DataSift: use `clients/datasift_account.py`, read [`reference/datasift-api.md`](../reference/datasift-api.md), and check https://developers.datasift.ai/ before adding a call. Don't invent endpoints.
- **If the job is counting and rules** (reports, audits, KPIs): do all of it in the script, including rendering the final dashboard. The model should never retype a number.
- On API/auth failure, return a clear failure result instead of raising, so the agent can say "it didn't run" honestly.
- A second file in `scripts/` is imported by name (`from insights import ...`). The gateway loader puts that folder on the path while the script loads, same as `python script.py`. Don't add the folder to `sys.path` yourself.
- Don't name a script after a Python standard library module, or after a file in `clients/`. `import json` and `import throttle` would hit your file instead.
- **A playbook skill** that runs other skills as steps checks each one with `clients/skill_gate.py` before it imports it (see `Skills/sales/underwrite/scripts/underwrite.py`). A step the employee doesn't hold, or has switched off, blocks or is reported as missing; it never runs anyway. The install refuses a playbook until its steps are on the same employee.
- **Writes** preview first and return the shared preview shape: `commit: false` and a `risk`, with the exact body that would be sent. The write runs only on the operator's yes in a later message. A sequence, automation or anything that acts on its own is saved switched off; turning it on is a separate approved write.

Test it: `python Skills/<category>/<skill>/scripts/<name>.py ...`

### 3. Write `SKILL.md`

```markdown
---
name: my-skill
description: "One sentence: what it does and when to use it. Quote it if it contains a colon."
---
# My Skill
- Inputs, required secrets, how to run (tool name + CLI), reply format, rules (read-only? limits?).
```

Leave the `model:` block out; step 6 writes it. Over 8,000 characters, only the description is in the prompt and the full runbook comes back on the first tool call, so put the rules the model needs every turn near the top.

### 4. Add the tool adapter

Paste `templates/skill/adapter.py.txt` into `app/skills.py` above `_ADAPTERS`, rename it, and register it under the skill folder name:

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

The schema is the contract. The manifest reads its inputs from it, and a schedule can only pass inputs it names. A tool that writes takes `commit` (and `confirm` for deletes) in its schema; the runtime holds both until the operator approves. Paid property detail goes through `Account.detail_budget(agent.detail_opens_per_pull)`, which is already this employee's ceiling for this skill.

Once it's installed, the operator can run it by asking that employee directly. Teammates **can't** run it with `delegate` yet.

To allow delegation, someone reviews one function in the skill's `scripts/` folder and confirms it only reads. Then add an entry for it in `app/delegable.py`: the script, the function, the fingerprint of the reviewed `scripts/` folder, and every input it accepts with a safe default. Use `fixed` for any flag that must stay one way. Delegated runs call that function directly, skip the adapter, refuse any other input, and can't change the account or spend. Nothing in `SKILL.md`, `config.json` or the adapter can grant this. Editing the scripts closes the entry until it's reviewed again.

Extras a tool result can carry (see `_lead_kpi_qa`):

- `_attach_text`: posted **verbatim** under the agent's reply (dashboards, tables).
- `_attach_files`: `[{"name": "x.csv", "content": "..."}]`, uploaded to the chat (Discord or Slack).
- Neither is shown to the model, so keep what the model sees small: counts and top items, not raw lists.

### 5. Write the offline test and the A/B cases

**The test** proves the script. `scripts/test_<skill>.py`, from the template's `test_example.py.txt`: synthetic data, no network, and only DataSift's answers faked, never the skill's own script. Check the numbers, a failed read, and for a skill that writes, that nothing is sent before approval. Load the skill from `Skills/` as the template does, not from one employee: a customer may move it or switch it off. A test that needs the five starter employees calls `starter_team.use()` (`scripts/starter_team.py`). Then name it in `reference/skill-tests.yaml`:

```yaml
my-skill: [test_my_skill]
```

`python scripts/skill_tests.py my-skill` shows whether it counts. A test that's skipped, fails, or never calls the skill's script doesn't, and the skill can't be locked onto an employee without one that does.

**The A/B cases** grade the model's reply.

`Skills/<category>/<skill>/ab_cases.yaml`, in the template's shape. Each case gives the **args** the agent would pass, the completed tool **result** every model answers from (synthetic, never a real customer record), and the **checks** that grade the reply:

```yaml
agent: diggs                      # whose voice the test answers in; doesn't limit who can hold it
tool: my_skill
task_type: Look up / summarize    # from the table in reference/models.md
baseline: anthropic:claude-sonnet-5-5
candidates:
  - openrouter:<the Artificial Analysis pick>    # steps in reference/models.md
  - openrouter:<challenger from a different model family>
cases:
  - name: normal request
    prompt: look up 110 Hawkins Rd
    args: {address: 110 Hawkins Rd}
    result: {ok: true, exit_code: 0, owner: {name: Pat Example}, value: 182000}
    checks:
      fields: [owner.name]        # the reply must state these values from the result
      require: ['\b182,?000\b']   # regexes the reply must match
      forbid: ['\bsaved\b']       # regexes it must not
      max_chars: 1900
```

Checks are `fields`, `require`, `forbid`, `max_chars`, `max_sentences` and `report_verbs`. Every case needs at least one `fields` or `require`. `args` can't carry `commit`, `commit_map`, `commit_note` or `post_note`: a benchmark never writes or spends. Include a failure case (`ok: false`) so a model that invents data fails. `ab_test_skill.py` rejects a bad file before it spends anything.

Check [Artificial Analysis](https://artificialanalysis.ai/leaderboards/models) live for the task type in [`reference/models.md`](../reference/models.md). Verify exact IDs, tool support and provider eligibility on [OpenRouter](https://openrouter.ai/api/v1/models). Include the eligible current primary, the top qualifying model and a different model family when available. The runtime requires `data_collection: deny` and `require_parameters: true`.

### 6. A/B test and route it

```powershell
python scripts/ab_test_skill.py <skill>                          # report only, to look first
python scripts/ab_test_skill.py <skill> --apply                  # route it
python scripts/ab_test_skill.py <skill> --apply --tool-cache     # slow skills: reuse the tool result across reruns
```

- Needs `ANTHROPIC_API_KEY` and `OPENROUTER_API_KEY` in `.env`. It spends a little on model calls; show the operator the cost comparison before deploying.
- Every model answers from the same cached tool result. A Sonnet rescue counts as a failed candidate attempt. Pick the cheapest model that matches Sonnet 5.5 and passes every critical check. Keep `anthropic:claude-sonnet-5-5` as the fallback, and as the primary if none qualify.
- `--apply` writes `model.primary` / `model.fallback` and a savings comment into `SKILL.md`, logs one row in `reference/models.md`, updates the savings table in `reference/cost-savings.md`, and **deletes its scratch files**. Everything temporary lives in one gitignored folder, `ab-testing/`. A report-only run or a refused `--apply` leaves the report there so you can read the failures.
- `--apply` refuses if Claude itself fails the checks (fix the prompt or the checks) or a candidate never actually answered (usually a bad/expired OpenRouter key: the log shows `401`).
- The benchmark is tied to `SKILL.md`, `ab_cases.yaml` and the scripts. Change any of them, even just the `agent:` line in `ab_cases.yaml`, and `check.py` says the benchmark is stale until you rerun it. A change to a resource, the adapter or a `clients/` library doesn't need a new benchmark, but it does need step 8's tests.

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

### 8. Add it to the employee, test and lock it

[`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md): `python scripts/install_skill.py <skill> <owner>` writes the manifest and the installed copy (it refuses a skill that skipped step 6), then `python scripts/assignments.py accept` runs the tests you named in step 5 against the installed copy, plus those of any skill it runs as a step, and locks the assignment. If one fails, nothing is locked.

---

## Checklist

This is the one checklist for a new or changed skill. Other guides link here.

- [ ] Built from `templates/skill/` in `Skills/<category>/<skill>/`; script works from the CLI
- [ ] Reads DataSift through `clients/`, with no invented endpoints and no account IDs in config
- [ ] If it calls an app, it imports that app's client from `clients/` (copied from the app project). It does not invent HTTP. See [`HOW_TO_CREATE_AN_APP.md`](HOW_TO_CREATE_AN_APP.md)
- [ ] Writes preview first in the shared shape and wait for the operator; anything that acts on its own is saved off
- [ ] A playbook checks each step with `clients/skill_gate.py`
- [ ] `SKILL.md` covers inputs, secrets, reply format, rules (frontmatter is valid YAML, no `model:` block by hand)
- [ ] Adapter registered in `app/skills.py`; its schema names every input
- [ ] `ab_cases.yaml` has `args`, `result` and `checks` per case, a failure case, and synthetic data only
- [ ] Artificial Analysis pick checked live; `ab_test_skill.py <skill> --apply` routed it (row in `reference/models.md`); cost comparison shown to the operator
- [ ] Offline test in `scripts/test_<skill>.py`, named in `reference/skill-tests.yaml`; `python scripts/skill_tests.py <skill>` passes
- [ ] New secrets in `.env.example`, `guides/API_KEYS_AND_SECRETS.md`, Fly
- [ ] Installed with `install_skill.py` on every employee that holds it (never a hand copy); each one's `assignments:` settings decided; `assignments.py accept` passed
- [ ] Owner's `CLAUDE.md`, `TEAM.md`, intro, and `AGENTS.md` table updated, claiming only what the skill does
- [ ] `ruff check .` and `python scripts/check.py` pass
