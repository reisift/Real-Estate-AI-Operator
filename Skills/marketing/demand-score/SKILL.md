---
name: demand-score
description: "Demand Score: unique investor buyers divided by property count, county-relative, for ZIPs and neighborhoods. High demand alone is not the farm."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 92.5% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002771 → $0.000206971).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Demand Score

**Use it when** they ask for Demand Score, buyer density, or unique buyers relative to property count. Farm rank is the skill that also needs opportunity and the value band.

**Tool:** `demand_score`, with `county`, two-letter `state`, and `property_type`. Pass `spend_usage` false only when they refused usage. Unique-buyer History opens spend usage if the packet does not already have them.

Demand Score is unique investor buyers divided by property count, shown as a percent. 0.30% means 3 unique buyers per 1,000 properties. `vs_county` is that ZIP over the county score (a multiple, not a percent). Do not publish other weights. High Demand Score is not the farm.

The digest posts under your reply. Copy numbers exactly. If unique buyers are missing, say Demand Score is missing.

Read-only on the CRM. Needs `DATASIFT_API_KEY`. Script: `scripts/demand_score.py`. Shared packet: `clients/market_packet.py`.
