---
name: market-analysis
description: "Full county market analysis in one call: weather, counts, value band, unique buyers, Demand Score, farm rank, buy box, and the closed-deal or leads overlay when asked. Runs playbooks/market-analysis.md in order with one unique-buyers pull."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-24: 89.2% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002992833 → $0.000324677).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# Market analysis

**Use it when** they ask for a market analysis, market research, the best ZIPs, where to market, or to analyze a county. One piece alone (weather, counts, buyers, band, Demand Score, farm rank, buy box, an overlay) is that piece's own tool. Doors per deal stays `doors_to_deal`.

**Tool:** `market_analysis`, with `county`, two-letter `state`, and `property_type`. If they did not name a type, ask once: single family only? Land and condos stay out unless they name them. Optional `closed_deals` (one closed-deal address per line, when they shared them), `leads` true when they asked to rank their leads, `lead_addresses` when they pasted a leads list.

Order, all inside the tool: market weather, property counts, value band, unique buyers, Demand Score, farm rank, buy box, then the overlays. Each piece reuses the county packet for six hours. Unique buyers runs once; if it fails or stops, Demand Score and the farm do not pay for it again.

Asking for the analysis in their own words is the approval for the unique-buyers usage. "Don't spend" or "no usage" in the same message runs it without, and the farm says unique-buyer demand is missing. A delegated request never spends.

## Reply

The full analysis posts under your reply: county card first, then the farm ZIPs, then the band, demand, counts, buy box, overlays, and a Missing list. Reply in exactly three sentences: the farm ZIPs in rank order; the value band; the biggest missing or failed piece, or that nothing is missing. Refused ZIPs, demand detail and the buy box are in the block, so leave them out unless asked. Copy numbers exactly. Never invent closings or a number that is in Missing. If the result is `blocked`, a required step is switched off for you: say which and that nothing ran. If `coverage.partial` is true, a step was off or failed; it's in Missing. Unknown demand is not zero demand.

Not this skill: Top 100 / Top 1000 lists, Visual Distress, saving a SiftMap preset, SMS, dialer, county scrapers.

Read-only on the CRM. Needs `DATASIFT_API_KEY`. Script: `scripts/market_analysis.py`. Needs the piece skills installed on the same agent. Shared packet: `clients/market_packet.py`.
