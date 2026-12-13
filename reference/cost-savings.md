# Cost savings: skill models vs Claude

What each skill saves by running on its A/B winner instead of the Claude baseline. `scripts/ab_test_skill.py --apply` updates this file automatically: it replaces the skill's row under **Current** and adds a row to **History**. Don't hand-edit between the `<!-- -->` markers. Rules for picking models: [models.md](models.md).

- **Skill step:** the part the skill's model handles, which is reading the tool result and writing the reply. This is what routing changes.
- **Whole run:** the full turn, including the agent's own Claude routing call before the tool. That part stays on Claude, so the percentage here is smaller.
- **Saved per 1,000 runs:** the whole-run difference × 1,000. A daily scheduled skill runs about 365 times a year.
- Costs are the average per run from the A/B test, using OpenRouter and Anthropic list prices on the test date.

## Current

<!-- savings:current:start -->
| Skill | Agent | Tested | Baseline | Winner | Quality (winner vs baseline) | Skill step | Skill step savings | Whole run | Whole run savings | Saved per 1,000 runs | Sample |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `datasift-record-lookup` | diggs | 2026-12-04 | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 100% vs 100% | $0.0222 → $0.00092 | 96% | $0.0329 → $0.0117 | 65% | $21.20 | 3 cases × 3 runs |
| `doors-to-deal` | atlas | 2026-12-11 | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 100% vs 100% | $0.0622 → $0.00069 | 99% | $0.0933 → $0.0317 | 66% | $61.56 | 2 cases × 2 runs |
| `lead-management-kpi-qa` | roma | 2026-12-04 | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 100% vs 75% | $0.0402 → $0.00136 | 97% | $0.0562 → $0.0174 | 69% | $38.80 | 2 cases × 2 runs |
<!-- savings:current:end -->

## History

Every `--apply`, oldest first. A rerun on the same day replaces that day's row.

<!-- savings:history:start -->
| Date | Skill | Baseline | Winner | Skill step savings | Whole run savings | Saved per 1,000 runs |
|---|---|---|---|---|---|---|
| 2026-12-04 | `datasift-record-lookup` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 96% | 65% | $21.20 |
| 2026-12-04 | `lead-management-kpi-qa` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 97% | 69% | $38.80 |
| 2026-12-11 | `doors-to-deal` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 99% | 66% | $61.56 |
<!-- savings:history:end -->
