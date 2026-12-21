---
name: buy-box
description: "Buy box from Sold Properties combinations of year built, sqft, and years owned, then the SiftMap remainder. Distinct from Market Finder Calculate and Doors to Deal."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 93.4% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.003093333 → $0.000205127).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Buy box

**Use it when** they ask for the buy box, what investors actually bought, or how many matching houses are left. Market Finder Calculate is a different number. Doors per deal stays `doors_to_deal`. Saving a preset is not this skill.

**Tool:** `buy_box`, with `county`, two-letter `state`, and `property_type`. Optional `zip`. If they did not name a type, ask once: single family only?

Sold Properties combinations rank by investor sales. Report average year built, sqft, and years owned. Leave beds and baths out unless they ask. If years owned is missing on the sale row, say so. Then count the SiftMap remainder.

The digest posts under your reply. Copy numbers exactly. If the result names a Sold Properties window, copy it. Do not invent a date range.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/buy_box.py`. Shared packet: `clients/market_packet.py`.
