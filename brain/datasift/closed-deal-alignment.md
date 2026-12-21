---
type: concept
created: 2026-12-20
updated: 2026-12-21
tags: [closed deals, pipeline, buy box, market analysis]
see_when:
  - closed deals
  - closed deal
  - deals we closed
  - deals they closed
  - deals i closed
  - my closed deals
  - pipeline analysis
  - concierge pipeline
  - pipeline overlay
  - keep closing
  - not getting in front
  - deals we are missing
  - overlay my deals
---
# Closed-deal alignment

See also [[datasift/methodology-market-analysis]], [[datasift/lead-management]], [[datasift/features/market-research/index]].

Market analysis ranks where investor deals already move. Closed-deal alignment asks a second question: do **their** closings sit in that farm, and does the recommended buy box keep them closing while also putting them in front of deals they are missing?

This is pipeline. It is not a board-hygiene audit, an activity report, or a snapshot of what sits in the CRM today.

## What they need to share
A closed-deal list with at least the property address. Close date, purchase price, sale price or assignment fee, rehab, profit, and lead source make the overlay sharper. A leads export is optional and separate.

If they share no deals, run the market farm and say the overlay is missing. Do not invent closings.

Live skill: `closed_deal_overlay`. It needs their addresses. Chat file drop is not wired.

## Overlay
1. Run the county farm first: type, Market Finder weather, unique buyers, value band, top in-band ZIPs, then neighborhoods.
2. Match each closing to a ZIP and a SiftMap neighborhood. A ZIP can sit on a county line. Attribute it to the county they named for that deal, or to the county they asked to analyze.
3. Count closings by ZIP and neighborhood. Compare that map to the farm.
4. Read the two gaps out loud:
   - **Keep closing:** farm ZIPs and neighborhoods where they already close. Do not pull them off a pocket that produces their deals just because another ZIP has a higher raw investor count.
   - **Not getting in front of:** in-band farm ZIPs with investor demand and unique buyers, and few or none of their closings. That is the new dataset.
5. Closings outside the farm are a third fact. They may be a cheaper pocket, a luxury niche, or a ZIP the rank missed. Say which. Do not silently drop a ZIP that produced their deals.

A farm that captures little of their actual closings is a mismatch. Say so and look at the ZIPs they close in before recommending a filter.

## Buy box from their closings
On each closing, open SiftMap detail when the address matches. Opening a property not already in the account or opened this month spends usage. Say that before a large pull.

From the closings, report:
- **Year built:** the 10th, 50th, and 90th percentile. The 90th is the usual year-built cap.
- **Living sqft:** middle 80%, 10th to 90th.
- **Beds and baths:** most common values, as a sanity check. Leave them off the default filter unless they ask.
- **Years owned:** use the longest of three signals when they exist: prior-owner tenure on the sold row, seller tenure from sale date minus last sale date, and the longest gap on History. A short tenure under two years is often an unknown sale date, not a true one-year hold. If more than about one in five measurable closings fall in that short bucket, recommend turning Unknown Sale Date on.
- **Value:** estimated value on those houses, not the discounted purchase price. The SiftMap value filter is estimated value.

Fewer than 4 closings in a county is too thin to rewrite the market value band. Use the market band and say the sample is small.

## Value band when deals exist
The market band is the property-weighted middle 80%. Their deals can sit a bit outside it because they buy at a discount to estimated value.

When a county has 4 or more closings:
- Take the union of the market band and the 10th to 90th percentile of those closings' estimated values.
- Drop a lone outlier at either tail when no second deal sits near it. The cluster has to be real.
- Round the low end down and the high end up to the nearest $25,000.

Counties with no closings keep the market band. If that band is unreasonably narrow, under about $50,000 wide, expand outward to at least $75,000 around the median.

## Recommended dataset
The list they should work is the intersection that still covers both jobs:
- Property type from the ask.
- Farm ZIPs, plus any ZIP that produced their closings and still sits in a workable band.
- Value band after the deal overlay.
- Year built, sqft, and years owned from the tighter of the market buy box and their closed-deal ranges, unless that cut would have excluded most of their closings. Then widen and say why.
- Years owned of 7 or more is the usual equity proxy when they have no equity filter. Unknown Sale Date stays on when the short-tenure check says so.
- MLS not listed, when the hunt is off-market.

Neighborhoods are optional. Start with ZIPs. If they add a neighborhood, the parent ZIP must stay in the search or SiftMap returns zero.

Count what is left on SiftMap. That remainder is the dataset. Saving the preset is a separate job and is not built.

## Leads, when they share them
Place each lead on a ZIP and neighborhood. Rank those ZIPs against the same farm. Show lead-source conversion when the file has source and status. A lead that already sold is not a live lead.

Do not turn this overlay into status drift, call counts, or who logged notes.

## What to say
Name the farm, the share of their closings that landed in it, the ZIPs they are missing, the buy-box ranges, the value band, the sample size, and every address that would not match. Copy numbers from the pull. Do not invent a closing, a profit, or a unique-buyer count.
