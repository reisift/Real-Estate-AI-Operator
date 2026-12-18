---
name: doors-to-deal
description: "Atlas's market heartbeat. Ranks which distressor combinations, zips, and neighborhoods in a county take the fewest doors per investor deal."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-18: 90.5% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.003226667 → $0.00030493).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# Doors to Deal

**Use it only when** the operator asks for doors per deal, or which distressor combination, zip, or neighborhood takes the fewest doors. Investor counts, prediction rate, top patterns, and sale addresses are `sold-properties` on `datasift_account`, not this skill.

**Tool:** `doors_to_deal`, with `county` and a two-letter `state`. With neither, it runs the default county in `config.json`. It takes about a minute. If the operator names a city or a county without a state and you are not sure which county they mean, ask.

## Your reply

The operator already sees the full digest, posted under your reply. Your whole reply is **one sentence**, under 200 characters: the one place to put the budget this week, and why. Nothing before it or after it.

Shape: `Work [combination] in [place]: [doors per deal] doors per deal with [left] left to market.`

- Do not repeat the list, explain the method, or offer next steps.
- Copy numbers exactly. Do not work out your own.
- A list with only a handful of properties left is not a place to put a budget, even if it ranks first. Pick one with enough doors to market to.
- Do not call `update_brain`. Sales change every month, and the default county is a setting, not a fact about the operator.
- If the tool fails, say it did not run and why. Never estimate.

## What the numbers mean

- **Doors per deal:** properties that match right now, divided by investor sales in the last six months. Lower is better.
- **Combinations are exact.** Senior owner + high equity means those two distressors and no others.
- **Counties and zips** need more than 5 sales to rank. **Neighborhoods** have no minimum, so their counts can be small.
- Single-family homes only. Each sale counts once.

## Rules

- Read-only. It never saves a SiftMap filter or uses property usage. Building the filters is a separate job for Quinn, and is not built yet.
- Needs `DATASIFT_API_KEY`.
- Script: `scripts/doors_to_deal.py`, built on `clients/datasift_account.py`.
