---
name: unique-buyers
description: "Count unique investor buyers from SiftMap History over 12 months. Names never come back. Opening details spends property usage."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 84.2% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002998333 → $0.000474529).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# Unique buyers

**Use it when** they ask for unique buyers, unique investors, or unique-buyer demand. Named outreach lists are Roma, not this skill. Raw investor transactions are not unique buyers.

**Tool:** `unique_buyers`, with `county`, two-letter `state`, and `property_type`. Optional `zip`. Pass `spend_usage` false only when they refused usage.

The pull opens SiftMap History and spends usage, capped. LLC names that share a core are one buyer. Never repeat a buyer name. If the count was not pulled, say unique-buyer demand is missing.

The digest posts under your reply. Copy numbers exactly. Name the 12-month window and any coverage gap.

Read-only on the CRM. Needs `DATASIFT_API_KEY`. Script: `scripts/unique_buyers.py`. Shared packet: `clients/market_packet.py`.
