---
name: closed-deal-overlay
description: "Overlay their closed deals on the farm: keep closing where they already produce, and name farm ZIPs they are not getting in front of. Needs their addresses."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 92.3% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.004035833 → $0.000311087).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Closed-deal overlay

**Use it when** they share closed deals and ask to line them up with the farm. If they share no deals, say the overlay is missing. Do not invent closings. This is pipeline, not board hygiene.

**Tool:** `closed_deal_overlay`, with `county`, two-letter `state`, `property_type`, and `addresses` (one address per line). Pass `spend_usage` true only when they approved opening those properties.

Place each closing on a ZIP. Keep-closing ZIPs already produce their deals. Farm ZIPs with no closings are deals they are not getting in front of. Fewer than 4 closings is too thin to rewrite the value band.

The digest posts under your reply. Copy numbers exactly. Name unmatched addresses.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/closed_deal_overlay.py`. Shared packet: `clients/market_packet.py`.
