---
name: market-weather
description: "Market Finder weather for a county, ZIP, or neighborhood: investor transactions, sold, DOM, inventory, median value. Use when they ask for that weather, not a full farm rank."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 87.7% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0024615 → $0.000301588).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Market weather

**Use it when** they ask for Market Finder weather, investor transactions, DOM, inventory, or median value for a named county, ZIP, or neighborhood. A full farm ranking is `farm_rank`, or the market-analysis playbook when they ask for the whole analysis. A how-many on the map stays `property_counts` or `map-search`.

**Tool:** `market_weather`, with `county`, two-letter `state`, and `property_type`. Optional `zip` or `neighborhood`. If they did not name a type, ask once: single family only?

Market Finder is always the last six completed months. The pull is filtered to the named property type. The screen and the Open API both take that filter.

The digest posts under your reply. Copy numbers exactly. Name the window. Do not invent a unique-buyer count from this pull.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/market_weather.py`. Shared packet: `clients/market_packet.py`.
