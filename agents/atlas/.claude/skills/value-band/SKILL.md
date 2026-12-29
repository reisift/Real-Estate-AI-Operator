---
name: value-band
description: "Property-weighted middle 80% value band for a county. Use when they ask for the value band or the price range to stay inside."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 87.1% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002562 → $0.000331057).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# Value band

**Use it when** they ask for the value band, middle 80%, or the price range the farm should stay inside. Farm rank uses this band. Do not invent their buy box from it.

**Tool:** `value_band`, with `county`, two-letter `state`, and `property_type`. If they did not name a type, ask once: single family only?

The band is the 10th to 90th percentile of ZIP median values, weighted by SiftMap inventory when counts were pulled. Round outward.

The digest posts under your reply. Copy the low and high exactly. Say whether it was inventory-weighted.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/value_band.py`. Shared packet: `clients/market_packet.py`.
