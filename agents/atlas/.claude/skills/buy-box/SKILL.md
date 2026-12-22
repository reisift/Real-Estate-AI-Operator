---
name: buy-box
description: "Buy box: the property avatar investors bought, the situations that made them sell ranked by investor sales, and a stack with SiftMap records, investor sales, and unique buyers per rung. Distinct from Market Finder Calculate and Doors to Deal."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 92.6% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.004358033 → $0.000324446).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Buy box

**Use it when** they ask for the buy box, what investors actually bought, the property avatar, or which situations sell. Market Finder Calculate is a different number. Doors per deal stays `doors_to_deal`. Saving a preset is not this skill.

**Tool:** `buy_box`, with `county`, two-letter `state`, and `property_type`. Optional `zip`. If they did not name a type, ask once: single family only?

The buy box is a range, not averages:

- **Avatar:** year built is the average plus or minus 25 years, never the last 10 years. Value is the middle 80% band. ZIPs are the farm (or the five with the most investor sales when there is no farm). Sqft and how long the seller owned it are shown, not filtered.
- **Situations:** the Sold Properties distressor flags each house had when it sold, ranked by the share of investor sales they cover. Per 1,000 records and lift compare each one with the avatar alone.
- **Stack:** start with the situation that covers the most sales, then add the one that makes the list sharpest. Each rung is: market to this, that is X records, X investor sales in the window, X unique buyers to sell to.

Situations marked turns over (foreclosure filings, probate, vacant) read high against today's records. They are ranked, not stacked. If Off-Market Investor Score is not on for this county, say so; the rest still runs.

The digest posts under your reply. Reply with the avatar and the stack rung that best fits the ask, in plain words. Copy numbers exactly. Copy the window. Do not invent a date range. `siftmap_search` plus a rung's `siftmap_filters` is the exact SiftMap search for that buy box.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/buy_box.py`. Shared packet: `clients/market_packet.py`.
