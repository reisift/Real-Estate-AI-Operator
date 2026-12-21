---
name: demand-score
description: "Demand Score: unique investor buyers divided by property count, county-relative, for ZIPs and neighborhoods. High demand alone is not the farm."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 90.8% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002767667 → $0.000253749).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# Demand Score

**Use it when** they ask for Demand Score, buyer density, or unique buyers relative to property count. Farm rank is the skill that also needs opportunity and the value band.

**Tool:** `demand_score`, with `county`, two-letter `state`, and `property_type`. Pass `spend_usage` false only when they refused usage. Unique-buyer History opens spend usage if the packet does not already have them.

Demand Score is unique investor buyers divided by property count. `vs_county` is that ZIP over the county score. Do not publish other weights. High Demand Score is not the farm.

The digest posts under your reply. Copy numbers exactly. If unique buyers are missing, say Demand Score is missing.

Read-only on the CRM. Needs `DATASIFT_API_KEY`. Script: `scripts/demand_score.py`. Shared packet: `clients/market_packet.py`.
