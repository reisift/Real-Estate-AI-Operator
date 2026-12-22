---
name: buy-box
description: "Buy box: the property avatar investors bought, the situations that made them sell ranked by investor sales, and a stack with SiftMap records, investor sales, and unique buyers per rung. Distinct from Market Finder Calculate and Doors to Deal."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 89.4% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.005630167 → $0.000596601).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember
  fallback: anthropic:claude-sonnet-5-5
---
# Buy box

**Use it when** they ask for the buy box, what investors actually bought, the property avatar, or which situations sell. Market Finder Calculate is a different number. Doors per deal stays `doors_to_deal`. Saving a preset is not this skill.

**Tool:** `buy_box`, with `county`, two-letter `state`, and `property_type`. Optional `zip`. If they did not name a type, ask once: single family only?

The buy box is a range, not averages:

- **Avatar:** year built is the average plus or minus 25 years, never the last 10 years. Value is the middle 80% band. ZIPs are the farm (or the five with the most investor sales when there is no farm). Sqft and how long the seller owned it are shown, not filtered.
- **Situations:** the Sold Properties distressor flags each house had when it sold, ranked like a data priority pyramid from fewest doors per investor sale to widest.
- **Buckets (mutually exclusive, top to bottom):**
  1. **Vacant** — vacant properties (excluded from the other three buckets).
  2. **Stacked** — multiple non-equity distressors with equity (`extra_equity_percent_min`), not vacant.
  3. **Ouchies** — single distressor only, not vacant.
  4. **Equity only** — equity with no other distressors, not vacant (also reports how many of those sales had Off-Market Investor Score in the target band on Sold Properties).
- **Combo niches:** AND pairs of evergreen situations (for example Absentee AND High equity). Hyper-focus lists under the buckets, fewest doors per sale first.
- **Single distressors and equity:** each situation alone, overlap included, fewest doors per investor sale to widest.
- **Data priority pyramid (`stack`):** expands outward (cumulative OR) from the tightest evergreen tier to the widest, showing cumulative records (% of avatar), cumulative investor sales (% captured), doors per sale, and unique buyers.
- **Volume and contact rate:** fewer doors per sale is not automatically better if the list is too small to produce deals. Work the tightest tiers first with high-contact channels, then expand down the pyramid until the list has enough volume to hit your deal target after contact rate.

Situations marked turns over (foreclosure filings, probate, vacant) read low on doors per sale against today's records. Work them as their own hot list at the tip of the pyramid; they stay out of the evergreen union. If Off-Market Investor Score is not on for this county, say so; the rest still runs.

The digest posts under your reply. Reply with the avatar, the pyramid tier that best fits the ask (noting the volume vs. contact-rate trade-off when recommending a tier), and the numbers copied exactly. Copy the window. Do not invent a date range. `siftmap_search` plus a rung's `siftmap_filters` is the exact SiftMap search for that buy box.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/buy_box.py`. Shared packet: `clients/market_packet.py`.
