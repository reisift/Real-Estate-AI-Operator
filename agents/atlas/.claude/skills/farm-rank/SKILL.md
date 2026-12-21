---
name: farm-rank
description: "Rank farm ZIPs that have high demand, high opportunity, and sit inside the value band. Refuse a high-demand ZIP with no opportunity or outside the band."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 83.7% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.003183333 → $0.000519777).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# Farm rank

**Use it when** they ask to rank the farm, pick farm ZIPs, or say which ZIPs to work after weather and counts. A full market analysis follows `playbooks/market-analysis.md`. This skill is the farm step. Doors per deal stays `doors_to_deal`.

**Tool:** `farm_rank`, with `county`, two-letter `state`, and `property_type`. Pass `spend_usage` false only when they refused usage.

The farm needs Demand Score, opportunity (investor transactions plus homes sold or inventory), and the middle 80% value band. A high-demand ZIP outside the band, or with no opportunity, is refused. Neighborhoods under 6 Market Finder investor transactions are too thin.

The digest posts under your reply. Name the farm ZIPs, refused ZIPs, the band, and any missing unique-buyer count. Copy numbers exactly.

Read-only on the CRM. Needs `DATASIFT_API_KEY`. Script: `scripts/farm_rank.py`. Shared packet: `clients/market_packet.py`.
