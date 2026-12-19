# Models: which LLM runs what

Use [Artificial Analysis](https://artificialanalysis.ai/leaderboards/models) to shortlist models. The individual skill's repeated tests decide the winner. A shortlist is **not** a benchmark result.

---

## The rules

1. **Sonnet 5.5 is the default, baseline and only Claude fallback.** Every agent talks, routes and hands off on `anthropic:claude-sonnet-5-5` through `ANTHROPIC_API_KEY`. An unavailable OpenRouter skill model falls back to Sonnet in production.
2. **Models are picked per skill, not per agent.** A direct skill's written reply and a scheduled summary use the skill winner. The live voice reply and an owner's synthesis of specialist findings use Sonnet. ElevenLabs handles transcription and speech, not reasoning.
3. **Cheapest model that doesn't lose quality.** A model must pass every critical check on every trial and match or exceed Sonnet's overall pass rate. Compare mean answer cost, then lower mean latency on a tie. Include Sonnet in the comparison; keep it when no challenger qualifies.
4. **Benchmark every new or changed skill before shipping.** Repeat the same synthetic completed tool exchanges against all models. No real property pulls, jobs, writes or agent routing calls. The answer calls themselves cost money.
5. **Write down the result.** The chosen model and its savings go in the skill's `SKILL.md` frontmatter, with one line in the log below and one row in the savings table, [`cost-savings.md`](cost-savings.md). Those are the permanent record; the full report is scratch in `ab-testing/` and is deleted once `--apply` routes the skill.
6. **No routing, no install.** A skill doesn't get added to any agent until it has been through this page. The code enforces it:
   - `scripts/install_skill.py` checks the latest log row against the winner, Sonnet fallback and a fingerprint of the canonical `SKILL.md`, `ab_cases.yaml` and skill Python scripts. An older benchmark cannot unlock changed files.
   - `app/skills.py` keeps any installed skill without `model.primary` switched off. The agent doesn't get the tool or its `SKILL.md`.

## The gate: new skill → agent

```powershell
# 1. Build Skills/<category>/<skill>/ and write ab_cases.yaml. Test the harness offline:
python -B -m unittest scripts.test_ab_routing
# 2. Paid: test the full shortlist and write the canonical route and ledgers.
python scripts/ab_test_skill.py <skill> --apply
# 3. Review the comparison and any changed winner. Refresh each assigned agent separately:
python scripts/install_skill.py <skill> <agent>
```

`--apply` never changes installed copies. For the current ten installs: `datasift-account` on atlas, diggs, quinn, reed and roma; `doors-to-deal` on atlas; `datasift-record-lookup` on diggs; `lead-management-kpi-qa`, `real-estate-comping` and `rehab-estimator` on roma. Use only the installer. Show the operator [the comparison](cost-savings.md) and flag changed winners **before deployment**.

## Picking the Artificial Analysis recommendation for a skill

1. Open https://artificialanalysis.ai/leaderboards/models. Use **Intelligence Index** for quality and **Cost per task** for price.
2. Decide what kind of task the skill is:

   | Task type | Examples | Minimum Intelligence Index |
   |---|---|---|
   | Look up / summarize structured data | CRM record lookup, list pulls | 25 |
   | Writing that goes to a person | SMS, email, seller follow-up | 35 |
   | Multi-step reasoning | Underwriting, offer math, negotiation | 50 |

   These minimums are starting points. Raise one if a skill fails its A/B checks.
3. Match the **exact release** to an ID in the [OpenRouter catalog](https://openrouter.ai/api/v1/models). Require `tools` in `supported_parameters` there and on a live (`status: 0`) endpoint for that **same ID** in the [ZDR inventory](https://openrouter.ai/api/v1/endpoints/zdr). Cross-check `https://openrouter.ai/api/v1/models/<publisher>/<model>/endpoints`. Do not count two hosts, aliases or effort levels as distinct models. Require `provider.data_collection=deny`, `provider.zdr=true` and `provider.require_parameters=true` on requests. Don't relax privacy to rescue an unavailable route.
4. Rank qualifying models by Intelligence Index ÷ cost per task. Put the highest-ranked exact model, a challenger from another family and the current primary if eligible in `candidates`. A Sonnet incumbent is already in `baseline`. Retest each skill independently; no incumbent bonus.
5. **Monthly review:** refresh these two public sources and compare availability, privacy, tool support, prices and rankings against the previous shortlist. Rerun the full gate after a change to any of those or to the skill. Compare the new decision with the previous log row for that skill before refreshing installs. Don't relabel older results.

### Shortlist checked 2026-12-18 (not a paid run)

The [live leaderboard](https://artificialanalysis.ai/leaderboards/models) returned these Intelligence Index / USD per task pairs. They identify candidates, not the effort settings or prices guaranteed by the app.

- **Both thresholds:** [Muse Ember 1.1](https://openrouter.ai/api/v1/models/meta/muse-ember-1.1/endpoints) (Max) 37.087 / $0.08817 ≈ 420.6 index points per dollar, highest eligible ratio at both 25 and 35. Exact ID `meta/muse-ember-1.1`.
- **Lookup / summarize, ≥25:** next family [GPT-6.1 Terra](https://openrouter.ai/api/v1/models/openai/gpt-6.1-terra/endpoints) (Low) 25.024 / $0.07827 ≈ 319.7. Use `openai/gpt-6.1-terra` for record lookup, account, comp anchors and rehab. For these last two the **script** did the math; the model reports the supplied values and gaps. Underwriting or computing offers would require the ≥50 screen.
- **Writing, ≥35:** next family [GPT-6.2 Sol](https://openrouter.ai/api/v1/models/openai/gpt-6.2-sol/endpoints) (Low) 35.913 / $0.22012 ≈ 163.2. Use `openai/gpt-6.2-sol` for the Doors to Deal recommendation and lead-management summary.
- **Incumbent:** [Muse Ember](https://openrouter.ai/api/v1/models/meta/muse-ember/endpoints) is `meta/muse-ember`, **not** 1.1. The [OpenRouter catalog](https://openrouter.ai/api/v1/models) reported its Artificial Analysis index as 36. No fresh cost-per-task pair for that older release was on the leaderboard; include it as the incumbent, not as the ranked pick.

All four IDs had tools in the catalog and on matching [ZDR-listed endpoints](https://openrouter.ai/api/v1/endpoints/zdr). Examples: `google-vertex/global` for both Muse releases, `azure` and `openai` for Terra and Sol. The inventory flagged `safety_retention: true` on these examples except Terra on Azure. A listed endpoint is evidence of an available route, **not** a provider pin or a guarantee against safety retention. The December 18 synthetic trials checked the inventory and denied provider data collection. The explicit [per-request ZDR restriction](https://openrouter.ai/docs/guides/features/zdr) was added after those trials and applies to both the runtime and future benchmarks.

## How a skill declares its model

In `SKILL.md` frontmatter:

```yaml
model:
  primary: openrouter:<openrouter-model-id>   # or the Sonnet baseline if it wins
  fallback: anthropic:claude-sonnet-5-5
```

Spec format is `anthropic:<id>` (Anthropic directly) or `openrouter:<id>` (OpenRouter). Without `model.primary` the skill is disabled. When Sonnet wins, primary and fallback are identical; the chain deduplicates them.

## Running an A/B test

```powershell
python scripts/ab_test_skill.py <skill>            # paid, report only
python scripts/ab_test_skill.py <skill> --apply    # paid, full test and canonical route
```

Use [the lookup cases](../Skills/research/datasift-record-lookup/ab_cases.yaml) as an example. Each file declares `agent`, `tool`, `task_type`, `baseline`, `candidates` and `cases`. Each case has a unique `name`, a `prompt`, read-only/preview `args`, a **synthetic completed** `result` (including error results) and `checks`. Never use real account data, credentials or a “job started” receipt. `--tool-cache` is accepted for old commands but does nothing: the fixtures are already frozen.

The model receives the canonical skill instructions without routing metadata and one finished tool exchange. No checks are sent. `fields` requires literal populated result fields; `require` and `forbid` are case-insensitive regex lists over normalized prose (`$42.5k` = `$42,500`). These are critical, along with no invented figures/IDs, exposed phones, write claims or new tool requests. Use paired labels and values to catch swapped numbers. `max_chars` and `max_sentences` affect overall quality. Include missing data and use contrast cases; regexes cannot prove arbitrary prose true.

Both keys are required. The default is two trials per case per model. `--apply` needs at least two trials, multiple cases, distinct model families and the complete configured matrix. `--case` and `--models` are report-only. If `app.llm` returns another model or a failed attempt, record all reported charges by actual model and count the trial as a critical failure. A perfect fallback answer earns no credit. No unpriced model wins. A failed/incomplete or zero-pass baseline, or no eligible model, blocks routing.

Reports show fallback rate, requested-model spend, other-model spend and latency separately. **New results measure only the answer step.** Whole-run columns are `—`; savings per 1,000 are the answer-cost difference × 1,000. Earlier whole-turn results below are historical, not comparable 5.5 runs. Scratch stays in gitignored `ab-testing/`. A report-only or refused run keeps its report; successful apply removes its own scratch and records the decision here and in [cost-savings.md](cost-savings.md).

## Keys

| Env var | Role |
|---|---|
| `ANTHROPIC_API_KEY` | Default and fallback for every agent and skill |
| `OPENROUTER_API_KEY` | Skill-level models picked by A/B test. Prices: https://openrouter.ai/models |

## A/B log

| Date | Skill | Task type | Baseline | Shortlisted models | Result |
|---|---|---|---|---|---|
| 2026-12-04 | `datasift-record-lookup` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.0222 → $0.00092 (96% cheaper). Whole turn $0.0329 → $0.0117 (65% cheaper). 3 cases × 3 runs. |
| 2026-12-04 | `lead-management-kpi-qa` | Writing that goes to a person (summary of computed KPIs) | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 75%). Skill phase $0.0402 → $0.00136 (97% cheaper). Whole turn $0.0562 → $0.0174 (69% cheaper). 2 cases × 2 runs. |
| 2026-12-11 | `doors-to-deal` | Writing that goes to a person (one line on top of a computed digest) | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.0622 → $0.00069 (99% cheaper). Whole turn $0.0933 → $0.0317 (66% cheaper). 2 cases × 2 runs. |
| 2026-12-15 | `real-estate-comping` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.1127 → $0.00157 (99% cheaper). Whole turn $0.2160 → $0.1048 (51% cheaper). 2 cases × 2 runs. |
| 2026-12-15 | `datasift-account` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 88%). Skill phase $0.1208 → $0.00094 (99% cheaper). Whole turn $0.2024 → $0.0826 (59% cheaper). 4 cases × 2 runs. |
| 2026-12-15 | `rehab-estimator` | Look up / summarize | `anthropic:claude-sonnet-4-6` | `openrouter:meta/muse-ember` | Winner `openrouter:meta/muse-ember` (100% vs baseline 100%). Skill phase $0.1251 → $0.00153 (99% cheaper). Whole turn $0.2486 → $0.1250 (50% cheaper). 2 cases × 2 runs. |
| 2026-12-18 | `doors-to-deal` | Writing that goes to a person (one line on top of a computed digest) | `anthropic:claude-sonnet-5-5`: 67% pass, 0 critical misses, 0/6 fallbacks (0%), $0.003256333 requested + $0 other, 1.06s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000312487 requested + $0 other, 2.18s<br>`openrouter:openai/gpt-6.2-sol`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.001794 requested + $0 other, 1.50s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000358822 requested + $0 other, 1.87s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 67%). Changed from `openrouter:meta/muse-ember`. Skill only $0.003256333 → $0.000312487 (90.4% savings). 3 cases × 2 trials. <!-- ab:68a18b522bf6cddbb6b80d674684adff55397caeb4ef56ad146b7512823dc811 --> |
| 2026-12-18 | `datasift-record-lookup` | Look up / summarize | `anthropic:claude-sonnet-5-5`: 50% pass, 3 critical misses, 0/6 fallbacks (0%), $0.007403 requested + $0 other, 2.57s | `openrouter:meta/muse-ember-1.1`: 50% pass, 3 critical misses, 0/6 fallbacks (0%), $0.000327457 requested + $0 other, 2.42s<br>`openrouter:openai/gpt-6.1-terra`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.00077765 requested + $0 other, 3.40s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000363149 requested + $0 other, 1.93s | Winner `openrouter:meta/muse-ember` (100% vs 50%). Unchanged. Skill only $0.007403 → $0.000363149 (95.1% savings). 3 cases × 2 trials. <!-- ab:32b3d95386cfcd804e08ea46e7fdcf0655f54cfc4aa474b6e9394dfd9a0a06dc --> |
| 2026-12-18 | `datasift-account` | Look up / summarize | `anthropic:claude-sonnet-5-5`: 50% pass, 4 critical misses, 0/8 fallbacks (0%), $0.00889175 requested + $0 other, 1.29s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/8 fallbacks (0%), $0.00019246 requested + $0 other, 1.39s<br>`openrouter:openai/gpt-6.1-terra`: 50% pass, 4 critical misses, 0/8 fallbacks (0%), $0.000725625 requested + $0 other, 2.70s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/8 fallbacks (0%), $0.000287166 requested + $0 other, 1.55s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 50%). Changed from `openrouter:meta/muse-ember`. Skill only $0.00889175 → $0.00019246 (97.8% savings). 4 cases × 2 trials. <!-- ab:183d3a388b335484277395c3470d65cc222225d5093101a9ad9ba56e62a6accd --> |
| 2026-12-18 | `rehab-estimator` | Look up / summarize (computed rehab matrix) | `anthropic:claude-sonnet-5-5`: 33% pass, 0 critical misses, 0/6 fallbacks (0%), $0.042452 requested + $0 other, 2.19s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000204929 requested + $0 other, 1.98s<br>`openrouter:openai/gpt-6.1-terra`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.00344495 requested + $0 other, 2.04s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000229109 requested + $0 other, 1.48s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 33%). Changed from `openrouter:meta/muse-ember`. Skill only $0.042452 → $0.000204929 (99.5% savings). 3 cases × 2 trials. <!-- ab:cb013c9e796151a783e406ead0f264a6ffd23d584a2a8730c324914ba85241cc --> |
| 2026-12-18 | `real-estate-comping` | Look up / summarize (computed comp anchors) | `anthropic:claude-sonnet-5-5`: 33% pass, 0 critical misses, 0/6 fallbacks (0%), $0.021834667 requested + $0 other, 1.22s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000282286 requested + $0 other, 2.07s<br>`openrouter:openai/gpt-6.1-terra`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.001872217 requested + $0 other, 2.54s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000212271 requested + $0 other, 4.06s | Winner `openrouter:meta/muse-ember` (100% vs 33%). Unchanged. Skill only $0.021834667 → $0.000212271 (99.0% savings). 3 cases × 2 trials. <!-- ab:eaa918e2a0d2aea2e65777d3b987f4bb00daa08179221fdaf1f72d19b50b8a40 --> |
| 2026-12-18 | `lead-management-kpi-qa` | Writing that goes to a person (summary of computed KPIs) | `anthropic:claude-sonnet-5-5`: 33% pass, 0 critical misses, 0/6 fallbacks (0%), $0.024655 requested + $0 other, 2.13s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000224949 requested + $0 other, 2.09s<br>`openrouter:openai/gpt-6.2-sol`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.004373867 requested + $0 other, 1.87s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000223171 requested + $0 other, 4.22s | Winner `openrouter:meta/muse-ember` (100% vs 33%). Unchanged. Skill only $0.024655 → $0.000223171 (99.1% savings). 3 cases × 2 trials. <!-- ab:1353f2e2a083566f61315caf53541c5d16fa61a6d93556a216590efd3ec04c0f --> |
| 2026-12-18 | `rehab-estimator` | Look up / summarize (computed rehab matrix) | `anthropic:claude-sonnet-5-5`: 33% pass, 0 critical misses, 0/6 fallbacks (0%), $0.042463667 requested + $0 other, 2.00s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000194024 requested + $0 other, 1.66s<br>`openrouter:openai/gpt-6.1-terra`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.003433283 requested + $0 other, 1.83s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000461457 requested + $0 other, 1.50s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 33%). Unchanged. Skill only $0.042463667 → $0.000194024 (99.5% savings). 3 cases × 2 trials. <!-- ab:9e4e48f15322631878ecd0e394b84915a8277dda87b17c0659b27762a869d95f --> |
| 2026-12-18 | `real-estate-comping` | Look up / summarize (computed comp anchors) | `anthropic:claude-sonnet-5-5`: 33% pass, 0 critical misses, 0/6 fallbacks (0%), $0.021833 requested + $0 other, 1.57s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000187813 requested + $0 other, 1.51s<br>`openrouter:openai/gpt-6.1-terra`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.001877217 requested + $0 other, 2.37s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000444969 requested + $0 other, 1.93s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 33%). Changed from `openrouter:meta/muse-ember`. Skill only $0.021833 → $0.000187813 (99.1% savings). 3 cases × 2 trials. <!-- ab:573b8647bb368d14c0087852fdb04c47f00cab5bf57538147233e902503efeec --> |
| 2026-12-18 | `doors-to-deal` | Writing that goes to a person (one line on top of a computed digest) | `anthropic:claude-sonnet-5-5`: 67% pass, 0 critical misses, 0/6 fallbacks (0%), $0.003226667 requested + $0 other, 1.31s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.00030493 requested + $0 other, 3.37s<br>`openrouter:openai/gpt-6.2-sol`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.001792 requested + $0 other, 2.00s<br>`openrouter:meta/muse-ember`: 100% pass, 0 critical misses, 0/6 fallbacks (0%), $0.000350123 requested + $0 other, 1.73s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 67%). Unchanged. Skill only $0.003226667 → $0.00030493 (90.5% savings). 3 cases × 2 trials. <!-- ab:07fba1676a55322fa927b66b6587660a6b9adc9c72c50b4f32d7812492b69af1 --> |
| 2026-12-19 | `datasift-account` | Look up / summarize | `anthropic:claude-sonnet-5-5`: 50% pass, 5 critical misses, 0/10 fallbacks (0%), $0.00296726 requested + $0 other, 2.29s | `openrouter:meta/muse-ember-1.1`: 100% pass, 0 critical misses, 0/10 fallbacks (0%), $0.0001625 requested + $0 other, 1.49s<br>`openrouter:openai/gpt-6.1-terra`: 70% pass, 3 critical misses, 0/10 fallbacks (0%), $0.00071934 requested + $0 other, 1.72s<br>`openrouter:meta/muse-ember`: 80% pass, 2 critical misses, 0/10 fallbacks (0%), $0.000149906 requested + $0 other, 1.05s | Winner `openrouter:meta/muse-ember-1.1` (100% vs 50%). Unchanged. Skill only $0.00296726 → $0.0001625 (94.5% savings). 5 cases × 2 trials. <!-- ab:1fe67b0f696a649902d44a07e46e3370bcbebec6dc098ac1e6fb5ee722d21086 --> |
