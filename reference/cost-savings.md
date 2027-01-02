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
| `account-lists` | quinn | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 100% | $0.0020543 → $0.000248267 | 87.9% | — | — | $1.81 (skill only) | 2 cases × 2 trials |
| `account-statuses` | quinn | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 75% | $0.0016818 → $0.000241227 | 85.7% | — | — | $1.44 (skill only) | 2 cases × 2 trials |
| `account-tags` | quinn | 2026-12-23 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 100% | $0.0018549 → $0.000259952 | 86.0% | — | — | $1.59 (skill only) | 2 cases × 2 trials |
| `acq-hygiene-audit` | roma | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 100% | $0.002083667 → $0.000432901 | 79.2% | — | — | $1.65 (skill only) | 3 cases × 2 trials |
| `buy-box` | atlas | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 100% | $0.005630167 → $0.000596601 | 89.4% | — | — | $5.03 (skill only) | 3 cases × 2 trials |
| `closed-deal-overlay` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 83% | $0.004035833 → $0.000311087 | 92.3% | — | — | $3.72 (skill only) | 3 cases × 2 trials |
| `custom-fields` | quinn | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 50% | $0.0032438 → $0.000254684 | 92.1% | — | — | $2.99 (skill only) | 2 cases × 2 trials |
| `datasift-account` | quinn | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 58% | $0.001978067 → $0.000184803 | 90.7% | — | — | $1.79 (skill only) | 6 cases × 2 trials |
| `datasift-record-lookup` | diggs | 2026-12-24 | `anthropic:claude-sonnet-5-5` | `openrouter:openai/gpt-6.1-terra` | 100% vs 67% | $0.004215667 → $0.00089265 | 78.8% | — | — | $3.32 (skill only) | 3 cases × 2 trials |
| `datasift-skip-trace` | diggs | 2027-01-02 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 75% | $0.00423695 → $0.00025092 | 94.1% | — | — | $3.99 (skill only) | 2 cases × 2 trials |
| `demand-score` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 83% | $0.002771 → $0.000206971 | 92.5% | — | — | $2.56 (skill only) | 3 cases × 2 trials |
| `directskip-skip-trace` | diggs | 2027-01-02 | `anthropic:claude-sonnet-5-5` | `anthropic:claude-sonnet-5-5` | 100% vs 100% | $0.00279025 → $0.00279025 | 0.0% | — | — | $0.00 (skill only) | 2 cases × 2 trials |
| `doors-to-deal` | atlas | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 67% | $0.001686667 → $0.000294314 | 82.6% | — | — | $1.39 (skill only) | 3 cases × 2 trials |
| `farm-rank` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 67% | $0.003138667 → $0.000559428 | 82.2% | — | — | $2.58 (skill only) | 3 cases × 2 trials |
| `kpi-engine` | quinn | 2026-12-24 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 80% vs 20% | $0.00441368 → $0.000576235 | 86.9% | — | — | $3.84 (skill only) | 5 cases × 2 trials |
| `lead-management-kpi-qa` | roma | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 83% | $0.007314833 → $0.000367169 | 95.0% | — | — | $6.95 (skill only) | 3 cases × 2 trials |
| `leads-overlay` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 67% | $0.003278833 → $0.000435999 | 86.7% | — | — | $2.84 (skill only) | 3 cases × 2 trials |
| `lm-hygiene-audit` | roma | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 100% vs 83% | $0.001745667 → $0.000312854 | 82.1% | — | — | $1.43 (skill only) | 3 cases × 2 trials |
| `market-analysis` | atlas | 2026-12-24 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 33% | $0.002992833 → $0.000324677 | 89.2% | — | — | $2.67 (skill only) | 3 cases × 2 trials |
| `market-weather` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 100% | $0.0024615 → $0.000301588 | 87.7% | — | — | $2.16 (skill only) | 3 cases × 2 trials |
| `property-counts` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 100% | $0.002898 → $0.000269189 | 90.7% | — | — | $2.63 (skill only) | 3 cases × 2 trials |
| `real-estate-comping` | roma | 2026-12-24 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 33% | $0.006623333 → $0.000297102 | 95.5% | — | — | $6.33 (skill only) | 3 cases × 2 trials |
| `records-filter-presets` | quinn | 2026-12-24 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 67% | $0.004735167 → $0.00036503 | 92.3% | — | — | $4.37 (skill only) | 3 cases × 2 trials |
| `rehab-estimator` | roma | 2026-12-29 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 33% | $0.011774233 → $0.000494824 | 95.8% | — | — | $11.28 (skill only) | 3 cases × 2 trials |
| `sequences` | quinn | 2026-12-24 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 75% | $0.0043197 → $0.000153221 | 96.5% | — | — | $4.17 (skill only) | 2 cases × 2 trials |
| `siftline` | quinn | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 100% | $0.0018055 → $0.000217448 | 88.0% | — | — | $1.59 (skill only) | 2 cases × 2 trials |
| `siftmap-buyer-finder` | roma | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 33% | $0.002744133 → $0.000382525 | 86.1% | — | — | $2.36 (skill only) | 3 cases × 2 trials |
| `siftmap-filter-presets` | quinn | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 67% | $0.002672667 → $0.000230848 | 91.4% | — | — | $2.44 (skill only) | 3 cases × 2 trials |
| `smartskip-skip-trace` | diggs | 2027-01-02 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 100% | $0.00337365 → $0.000226858 | 93.3% | — | — | $3.15 (skill only) | 2 cases × 2 trials |
| `task-presets` | quinn | 2026-12-22 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 75% | $0.0018112 → $0.000160544 | 91.1% | — | — | $1.65 (skill only) | 2 cases × 2 trials |
| `trestleiq-number-score` | diggs | 2027-01-02 | `anthropic:claude-sonnet-5-5` | `anthropic:claude-sonnet-5-5` | 100% vs 100% | $0.0028981 → $0.0028981 | 0.0% | — | — | $0.00 (skill only) | 2 cases × 2 trials |
| `underwrite` | roma | 2026-12-29 | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 100% vs 100% | $0.002063433 → $0.000367203 | 82.2% | — | — | $1.70 (skill only) | 3 cases × 2 trials |
| `unique-buyers` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 83% | $0.002998333 → $0.000474529 | 84.2% | — | — | $2.52 (skill only) | 3 cases × 2 trials |
| `value-band` | atlas | 2026-12-21 | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 100% vs 50% | $0.002562 → $0.000331057 | 87.1% | — | — | $2.23 (skill only) | 3 cases × 2 trials |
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
| 2026-12-20 | `sift-market-research` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 87.4% | — | $4.11 (skill only) |
| 2026-12-21 | `unique-buyers` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 84.2% | — | $2.52 (skill only) |
| 2026-12-21 | `value-band` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 87.1% | — | $2.23 (skill only) |
| 2026-12-21 | `closed-deal-overlay` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 92.3% | — | $3.72 (skill only) |
| 2026-12-21 | `leads-overlay` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 86.7% | — | $2.84 (skill only) |
| 2026-12-21 | `property-counts` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 90.7% | — | $2.63 (skill only) |
| 2026-12-21 | `market-weather` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 87.7% | — | $2.16 (skill only) |
| 2026-12-21 | `datasift-account` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 90.7% | — | $1.79 (skill only) |
| 2026-12-21 | `siftmap-buyer-finder` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 86.1% | — | $2.36 (skill only) |
| 2026-12-21 | `underwrite` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 88.5% | — | $2.20 (skill only) |
| 2026-12-21 | `demand-score` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 92.5% | — | $2.56 (skill only) |
| 2026-12-21 | `farm-rank` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 82.2% | — | $2.58 (skill only) |
| 2026-12-21 | `market-analysis` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 90.0% | — | $2.62 (skill only) |
| 2026-12-21 | `buy-box` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 92.6% | — | $4.03 (skill only) |
| 2026-12-22 | `buy-box` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 89.4% | — | $5.03 (skill only) |
| 2026-12-22 | `market-analysis` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 87.0% | — | $2.55 (skill only) |
| 2026-12-22 | `lead-management-kpi-qa` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 95.0% | — | $6.95 (skill only) |
| 2026-12-22 | `lm-hygiene-audit` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 82.1% | — | $1.43 (skill only) |
| 2026-12-22 | `acq-hygiene-audit` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 79.2% | — | $1.65 (skill only) |
| 2026-12-22 | `doors-to-deal` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 82.6% | — | $1.39 (skill only) |
| 2026-12-22 | `task-presets` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 91.1% | — | $1.65 (skill only) |
| 2026-12-22 | `account-tags` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 86.8% | — | $1.61 (skill only) |
| 2026-12-22 | `account-lists` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 87.9% | — | $1.81 (skill only) |
| 2026-12-22 | `records-filter-presets` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 92.1% | — | $4.36 (skill only) |
| 2026-12-22 | `siftmap-filter-presets` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 91.4% | — | $2.44 (skill only) |
| 2026-12-22 | `siftline` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 88.0% | — | $1.59 (skill only) |
| 2026-12-22 | `custom-fields` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 92.1% | — | $2.99 (skill only) |
| 2026-12-22 | `account-statuses` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 85.7% | — | $1.44 (skill only) |
| 2026-12-22 | `sequences` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 90.4% | — | $2.87 (skill only) |
| 2026-12-23 | `account-tags` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 86.0% | — | $1.59 (skill only) |
| 2026-12-23 | `kpi-engine` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember` | 86.7% | — | $3.89 (skill only) |
| 2026-12-23 | `records-filter-presets` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 92.1% | — | $4.51 (skill only) |
| 2026-12-23 | `underwrite` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 86.4% | — | $2.14 (skill only) |
| 2026-12-23 | `rehab-estimator` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 98.0% | — | $11.36 (skill only) |
| 2026-12-24 | `records-filter-presets` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 92.3% | — | $4.37 (skill only) |
| 2026-12-24 | `datasift-record-lookup` | `anthropic:claude-sonnet-5-5` | `openrouter:openai/gpt-6.1-terra` | 78.8% | — | $3.32 (skill only) |
| 2026-12-24 | `market-analysis` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 89.2% | — | $2.67 (skill only) |
| 2026-12-24 | `real-estate-comping` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 95.5% | — | $6.33 (skill only) |
| 2026-12-24 | `rehab-estimator` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 97.1% | — | $11.29 (skill only) |
| 2026-12-24 | `underwrite` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 84.9% | — | $2.15 (skill only) |
| 2026-12-24 | `sequences` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 96.5% | — | $4.17 (skill only) |
| 2026-12-24 | `kpi-engine` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 86.9% | — | $3.84 (skill only) |
| 2026-12-25 | `rehab-estimator` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 98.4% | — | $11.40 (skill only) |
| 2026-12-29 | `underwrite` | `anthropic:claude-sonnet-5-5` | `openrouter:xiaomi/mimo-v2.6-pro` | 82.2% | — | $1.70 (skill only) |
| 2026-12-29 | `rehab-estimator` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 95.8% | — | $11.28 (skill only) |
| 2027-01-02 | `datasift-skip-trace` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 94.1% | — | $3.99 (skill only) |
| 2027-01-02 | `smartskip-skip-trace` | `anthropic:claude-sonnet-5-5` | `openrouter:meta/muse-ember-1.1` | 93.3% | — | $3.15 (skill only) |
| 2027-01-02 | `directskip-skip-trace` | `anthropic:claude-sonnet-5-5` | `anthropic:claude-sonnet-5-5` | 0.0% | — | $0.00 (skill only) |
| 2027-01-02 | `trestleiq-number-score` | `anthropic:claude-sonnet-5-5` | `anthropic:claude-sonnet-5-5` | 0.0% | — | $0.00 (skill only) |
<!-- savings:history:end -->
