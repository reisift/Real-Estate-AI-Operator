# Market analysis (Atlas)

County farm, buy box, and optional closed-deal or leads overlay. **Not an employee.** Atlas runs it with one tool, `market_analysis`, which calls the piece skills in this order in Python. The pieces stay separate tools for single asks.

Top 100 / Top 1000, Visual Distress, deeper doors-to-deal, and Dropbox are later. Do not claim them here. Saving a SiftMap search as a preset is Quinn.

## When to use which path

| Ask | Run |
|---|---|
| Market weather, DOM, inventory, median value | `market_weather` alone |
| How many houses, or the 40-100 AI band | `property_counts` alone |
| Unique buyers | `unique_buyers` alone |
| Value band / middle 80% | `value_band` alone |
| Demand Score | `demand_score` alone |
| Rank the farm / which ZIPs to work | `farm_rank` alone |
| Buy box / property avatar / what investors bought / which situations sell | `buy_box` alone |
| Overlay our closed deals | `closed_deal_overlay` alone, after the farm is in the packet |
| Rank our leads against the farm | `leads_overlay` alone |
| "Run a market analysis" / where to market / best ZIPs | `market_analysis` (this playbook) |
| Doors per deal | `doors_to_deal` alone, after the farm if they asked for both |

A full market analysis uses this playbook. A single piece uses that skill alone.

## Order

1. Type gate. If they did not name a type, ask once: single family only? Land and condos stay out unless they name them.
2. `market_weather` — county card and ZIP weather. Market Finder is the last six completed months.
3. `property_counts` — SiftMap inventory for the county, each ZIP, and each neighborhood. If the county has Off-Market Investor Score, count 40-100 and Sold Properties accuracy in that band. If it does not, say the add-on is off.
4. `value_band` — property-weighted middle 80%.
5. `unique_buyers` — SiftMap History over 12 months. Names never come back. This spends property usage: asking for the analysis approves it, "don't spend" in the same message turns it off. It runs once; if it fails or stops, Demand Score and the farm do not pay for it again.
6. `demand_score` — unique buyers divided by property count, county-relative. High demand alone is not the farm.
7. `farm_rank` — high demand, high opportunity, inside the value band. Refuse a high-demand ZIP outside the band or with no opportunity. About five ZIPs, then neighborhoods inside them. Neighborhoods under 6 Market Finder investor transactions are too thin.
8. `buy_box` — the property avatar as ranges (year built average plus or minus 25, never the last 10 years; value band; farm ZIPs), then the four REISift buckets (Vacant, Stacked, Ouchies, Equity only), the AI Score breakdown of investor sales, combo niches, single situations by doors per sale, and the data priority pyramid. Each list: SiftMap records, investor sales, unique buyers, doors per sale, and the exact SiftMap search for a later preset. Sqft and seller tenure are shown, not filtered. Beds and baths stay out unless they ask.
9. If they shared closed-deal addresses, `closed_deal_overlay`. If they did not, say the overlay is missing. Do not invent closings.
10. If they asked to rank leads, or shared a leads list, `leads_overlay`. Account first. Pasted addresses when they share a list. Chat file drop and Dropbox are not wired.
11. Doors per deal only if they asked, as its own `doors_to_deal` call after the analysis. The live skill is the short exact-combination rank. The deeper singles-and-combinations matrix is not a live skill.
12. Say every window, every type, and every missing number.

Every piece reuses the county packet for six hours. A piece that already landed is not pulled again.

Each piece is a step, so Atlas has to hold that skill. Market weather is required: if it isn't installed on Atlas or is switched off under `assignments:` in his `agent.yaml`, the analysis stops before it pulls anything. Any other piece that's off is skipped, never run anyway, and the result marks the coverage partial and lists it under Missing. A ZIP whose unique buyers didn't come back has unknown demand, not zero demand; the county score covers only the measured ZIPs and says how many.

## Reply

The tool posts the full analysis under the reply: county card first, then the farm ZIPs, band, demand, counts, buy box, overlays, and a Missing list. Atlas replies in two or three sentences: farm ZIPs by rank, the band, the biggest missing piece. Copy numbers exactly. Name the window and the type.

## Not this playbook

- Top 100 / Top 1000 lists
- Visual Distress
- Saving a SiftMap preset
- SMS, dialer, or a county scraper
