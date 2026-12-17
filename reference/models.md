# Models: which LLM runs what

**Source of truth:** [Artificial Analysis — model comparisons](https://artificialanalysis.ai/models) (Tyler, 2026-12-02). It compares models on quality, speed and price, and tracks what each is best for. Check it whenever a new skill is made. Rankings change monthly, so this page holds the rules, not a copy of their leaderboard.

---

## The rules

1. **Anthropic is the default and the fallback.** Every agent talks, routes and hands off on Claude through `ANTHROPIC_API_KEY` (`agent.yaml` → `model`). If a skill's model fails or its key is missing, the turn falls back to Claude.
2. **Models are picked per skill, not per agent.** When an agent uses a skill, the rest of that turn (reading the skill's result and writing the reply) runs on that skill's model.
3. **Cheapest model that doesn't lose quality.** For each skill, take what Artificial Analysis recommends for that kind of task and run it through OpenRouter (`OPENROUTER_API_KEY`). The skill uses the cheapest model that matches the Anthropic baseline on the skill's quality checks.
4. **Every new skill gets an A/B test before it ships.** It runs on the Anthropic baseline and on the Artificial Analysis pick, using the same inputs and checks, and the results are compared on cost.
5. **Write down the result.** The chosen model and its savings go in the skill's `SKILL.md` frontmatter, with one line in the log below and one row in the savings table, [`cost-savings.md`](cost-savings.md). Those are the permanent record; the full report is scratch in `ab-testing/` and is deleted once `--apply` routes the skill.
6. **No routing, no install.** A skill doesn't get added to any agent until it has been through this page. The code enforces it:
   - `scripts/install_skill.py` refuses to install a skill that has no `ab_cases.yaml`, no A/B report, or no `model.primary`.
   - `app/skills.py` keeps any installed skill without `model.primary` switched off. The agent doesn't get the tool or its `SKILL.md`.

## The gate: new skill → agent

```powershell
# 1. Build the skill in Skills/<skill>/ and write Skills/<skill>/ab_cases.yaml
#    (task_type, baseline, candidates = the Artificial Analysis pick, cases + checks).
# 2. A/B it and write the winner into SKILL.md + the log below:
python scripts/ab_test_skill.py <skill> --apply
# 3. Only now install it on the agent:
python scripts/install_skill.py <skill> <agent>
```

Rerun step 2 when Artificial Analysis rankings or OpenRouter prices move (check monthly). `--apply` updates every installed copy.

## Picking the Artificial Analysis recommendation for a skill

1. Open https://artificialanalysis.ai/leaderboards/models. Use **Intelligence Index** for quality and **Cost per task** for price.
2. Decide what kind of task the skill is:

   | Task type | Examples | Minimum Intelligence Index |
   |---|---|---|
   | Look up / summarize structured data | CRM record lookup, list pulls | 25 |
   | Writing that goes to a person | SMS, email, seller follow-up | 35 |
   | Multi-step reasoning | Underwriting, offer math, negotiation | 50 |

   These minimums are starting points. Raise one if a skill fails its A/B checks.
3. Keep only models above that minimum that OpenRouter serves with tool support. Check `supported_parameters` includes `tools` at https://openrouter.ai/api/v1/models.
4. Rank them by intelligence per dollar (Intelligence Index ÷ cost per task). The top one is the recommendation.
5. A/B it against the Anthropic baseline. If it fails a check, try the next one down.

## How a skill declares its model

In `SKILL.md` frontmatter:

```yaml
model:
  primary: openrouter:<openrouter-model-id>   # the A/B winner
  fallback: anthropic:claude-sonnet-4-6       # Claude via ANTHROPIC_API_KEY
```

Spec format is `anthropic:<id>` (Anthropic API directly) or `openrouter:<id>` (OpenRouter). No `model:` block means the skill runs on the agent's Claude model. The code is in `app/llm.py` (calls and cost), `app/skills.py` (`skill_models`) and `app/runner.py` (switches model after a skill runs).

## Running an A/B test

```powershell
python scripts/ab_test_skill.py <skill>            # report only
python scripts/ab_test_skill.py <skill> --apply    # report + route the skill to the winner
```

Test cases and quality checks live in `Skills/<skill>/ab_cases.yaml`. The script tests the canonical `Skills/<skill>` copy, so the skill doesn't need to be installed first. The agent's Claude model routes and calls the tool, and the model under test writes the reply. Tool results are cached, so both models answer from the same data (`--tool-cache` keeps them on disk across reruns, for slow skills). Everything the run writes goes in one gitignored folder, `ab-testing/`: the report (`<skill>-<date>.md`), the tool cache, and the staged skill copy. A report-only run or a refused `--apply` keeps the report there so you can read the failures. A successful `--apply` deletes that skill's files.

## Keys

| Env var | Role |
|---|---|
| `ANTHROPIC_API_KEY` | Default and fallback for every agent and skill |
| `OPENROUTER_API_KEY` | Skill-level models picked by A/B test. Prices: https://openrouter.ai/models |

## A/B log

| Date | Skill | Task type | Baseline | Artificial Analysis pick | Result |
|---|---|---|---|---|---|
| 2026-12-04 | `datasift-record-lookup` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.0222 → $0.00092 (96% cheaper). Whole turn $0.0329 → $0.0117 (65% cheaper). 3 cases × 3 runs. |
| 2026-12-04 | `lead-management-kpi-qa` | Writing that goes to a person (summary of computed KPIs) | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 75%). Skill phase $0.0402 → $0.00136 (97% cheaper). Whole turn $0.0562 → $0.0174 (69% cheaper). 2 cases × 2 runs. |
| 2026-12-11 | `doors-to-deal` | Writing that goes to a person (one line on top of a computed digest) | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.0622 → $0.00069 (99% cheaper). Whole turn $0.0933 → $0.0317 (66% cheaper). 2 cases × 2 runs. |
| 2026-12-15 | `real-estate-comping` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.1127 → $0.00157 (99% cheaper). Whole turn $0.2160 → $0.1048 (51% cheaper). 2 cases × 2 runs. |
| 2026-12-15 | `datasift-account` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 88%). Skill phase $0.1208 → $0.00094 (99% cheaper). Whole turn $0.2024 → $0.0826 (59% cheaper). 4 cases × 2 runs. |
| 2026-12-15 | `rehab-estimator` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.1251 → $0.00153 (99% cheaper). Whole turn $0.2486 → $0.1250 (50% cheaper). 2 cases × 2 runs. |
