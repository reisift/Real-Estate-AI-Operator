---
name: siftmap-buyer-finder
description: "Ranked cash-buyer list around one property or ZIP from SiftMap sale history: who bought, how (flip, wholesale, wholetail, hold), how often, portfolio size, cash share, $/sqft. For dispositions. Not comps."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 86.1% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002744133 → $0.000382525).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---
# SiftMap buyer finder

**Use it when** they ask who is buying around an address or in a ZIP, for a buyer list, cash buyers, or buyers for a deal. Comps (ARV, as-is, wholesale anchor) are `real-estate-comping`. Unique-buyer counts for a market are Atlas.

**Tool:** `siftmap_buyer_finder`, with `address`, or `zip` + `county` + two-letter `state`. Optional `property_type` (default single family), `months` (default 6, max 12), `refresh` to ignore the 6-hour cache.

## What it does

1. Resolves the subject's ZIP, county and state from SiftMap.
2. Searches investor sales in that ZIP inside the window (flip, wholesale, wholetail, rental, pending).
3. Opens each record's sale history. Records already opened this month go first and are free. Paid opens stop at 250 per run. A delegated call opens only free records.
4. Tags every sale with the DataSift sales-tagging rules (`clients/tag_classifier.py`). A flip buy counts when the buy or its resale is in the window. Bank, government, REIT and interfamily buyers drop out. iBuyers are listed apart and are not wholesale buyers.
5. Threads LLC names that share a core into one buyer.
6. Ranks by purchases, then portfolio size, then cash share, then recency.

Tiers:
- **Tier 1 hot:** 3+ purchases, or owns 10+.
- **Tier 2 warm:** 2 purchases, owns 5-9, or an active portfolio (owns 4+ and bought in the last 6 months).
- **Tier 3 cold:** one purchase.

Portfolio size is the property's current owner count from SiftMap. Only the newest buyer on a record gets it.

## Reply

The digest posts under your reply with Tier 1 and Tier 2. Answer what they asked in a sentence or two. Copy numbers exactly. Name the window and the paid opens. Florida LLCs carry a Sunbiz search link; other states have no officer lookup yet. Never invent phone numbers or emails. This list has entity names only.

If it stopped on usage, say how many records it opened and that the list is partial.

Read-only on the CRM. Needs `DATASIFT_API_KEY`. Script: `scripts/buyer_finder.py`. Engine: `clients/buyer_list.py`.
