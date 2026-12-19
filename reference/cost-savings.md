# Cost savings: skill models vs Claude

What each skill saves by running on its A/B winner instead of the Claude baseline. `scripts/ab_test_skill.py --apply` updates this file automatically: it replaces the skill's row under **Current** and adds a row to **History**. Don't hand-edit between the `<!-- -->` markers. Rules for picking models: [models.md](models.md).

- **Current results measure the written answer only.** Every model received the same completed synthetic tool results. The quality percentages are pass rates on these cases, not estimates of production accuracy.
- **Skill step:** average model cost to turn the supplied result into an answer, using reported usage and pricing on the test date. Savings per 1,000 are the difference × 1,000 such answers.
- **Whole run:** `—` means not measured. These tests exclude routing, delegation, speech, live property pulls and other operations. Don't apply the savings percentages to the entire conversation or monthly bill.
- Historical rows with whole-run savings used a different test that included routing. Their per-1,000 figures are whole-run estimates.

## Current

<!-- savings:current:start -->
| Skill | Agent | Tested | Baseline | Winner | Quality (winner vs baseline) | Skill step | Skill step savings | Whole run | Whole run savings | Saved per 1,000 runs | Sample |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `datasift-account` | quinn | 2026-12-19 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 50% | $0.00296726 → $0.0001625 | 94.5% | — | — | $2.80 (skill only) | 5 cases × 2 trials |
| `datasift-record-lookup` | diggs | 2026-12-18 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 50% | $0.007403 → $0.000363149 | 95.1% | — | — | $7.04 (skill only) | 3 cases × 2 trials |
| `doors-to-deal` | atlas | 2026-12-18 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 67% | $0.003226667 → $0.00030493 | 90.5% | — | — | $2.92 (skill only) | 3 cases × 2 trials |
| `lead-management-kpi-qa` | roma | 2026-12-18 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 33% | $0.024655 → $0.000223171 | 99.1% | — | — | $24.43 (skill only) | 3 cases × 2 trials |
| `real-estate-comping` | roma | 2026-12-18 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 33% | $0.021833 → $0.000187813 | 99.1% | — | — | $21.65 (skill only) | 3 cases × 2 trials |
| `rehab-estimator` | roma | 2026-12-18 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 33% | $0.042463667 → $0.000194024 | 99.5% | — | — | $42.27 (skill only) | 3 cases × 2 trials |
<!-- savings:current:end -->

## History

Every `--apply`, oldest first. A rerun on the same day replaces that day's row.

<!-- savings:history:start -->
| Date | Skill | Baseline | Winner | Skill step savings | Whole run savings | Saved per 1,000 runs |
|---|---|---|---|---|---|---|
| 2026-12-04 | `datasift-record-lookup` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 96% | 65% | $21.20 |
| 2026-12-04 | `lead-management-kpi-qa` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 97% | 69% | $38.80 |
| 2026-12-11 | `doors-to-deal` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 99% | 66% | $61.56 |
| 2026-12-15 | `real-estate-comping` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 99% | 51% | $111.22 |
| 2026-12-15 | `datasift-account` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 99% | 59% | $119.80 |
| 2026-12-15 | `rehab-estimator` | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | 99% | 50% | $123.58 |
| 2026-12-18 | `datasift-record-lookup` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 95.1% | — | $7.04 (skill only) |
| 2026-12-18 | `datasift-account` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 97.8% | — | $8.70 (skill only) |
| 2026-12-18 | `lead-management-kpi-qa` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 99.1% | — | $24.43 (skill only) |
| 2026-12-18 | `rehab-estimator` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 99.5% | — | $42.27 (skill only) |
| 2026-12-18 | `real-estate-comping` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 99.1% | — | $21.65 (skill only) |
| 2026-12-18 | `doors-to-deal` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 90.5% | — | $2.92 (skill only) |
| 2026-12-19 | `datasift-account` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 94.5% | — | $2.80 (skill only) |
<!-- savings:history:end -->
