---
name: property-counts
description: "SiftMap residential inventory for a county, ZIP, or neighborhood, plus Off-Market Investor Score 40-100 counts and Sold Properties accuracy when that county is licensed."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 90.7% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002898 → $0.000269189).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Property counts

**Use it when** they ask how many houses, property counts, inventory, or the 40-100 AI band for a named place. A single free map count can still be `map-search`. Demand Score and farm rank are separate skills.

**Tool:** `property_counts`, with `county`, two-letter `state`, and `property_type`. Optional `zip` or `neighborhood`. A county pull counts the county, each ZIP, and each neighborhood. A named neighborhood also returns the parent ZIP. If they did not name a type, ask once: single family only?

The script checks whether this county shows Off-Market Investor Score. If it does, it counts SiftMap 40-100 and Sold Properties 40-100 accuracy. If it does not, say the add-on is off. Do not invent a score.

The digest posts under your reply. Copy numbers exactly. Name the type and that SiftMap is today's snapshot.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/property_counts.py`. Shared packet: `clients/market_packet.py`.
