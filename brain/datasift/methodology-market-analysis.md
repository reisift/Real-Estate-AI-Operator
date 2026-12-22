---
type: concept
created: 2026-12-20
updated: 2026-12-21
tags: [market analysis, buy box, best zip, sold properties, siftmap, closed deals, doors per deal]
see_when:
  - market analysis
  - best zip
  - best zips
  - best zip codes
  - buy box
  - buy block
  - investor activity
  - unique investors
  - unique buyers
  - flippers paid
  - purchase price flippers
  - wholesale purchase
  - last 9 months
  - last nine months
  - where to market
  - top zip
  - leads rank
  - our leads rank
  - in my records
  - closed deals
  - pipeline analysis
  - doors to deal
  - doors per deal
  - market opportunity
  - opportunity report
---
# Market analysis (operator)

See also [[datasift/features/market-research/index]], [[datasift/features/siftmap/index]], [[datasift/methodology-comps]], [[datasift/lead-management]], [[datasift/acquisitions]], [[datasift/dispositions]], [[datasift/closed-deal-alignment]], [[datasift/market-opportunity]].

This page is the method. Product screens stay on the feature pages. Atlas runs a full market analysis in one `market_analysis` call (`playbooks/market-analysis.md`), which runs `market_weather`, `property_counts`, `value_band`, `unique_buyers`, `demand_score`, `farm_rank`, `buy_box`, then `closed_deal_overlay` or `leads_overlay` when they share those lists. Use the matching skill when they ask for one piece alone. A single Market Finder or Sold Properties number can still come from the account. Do not invent a number the pull did not return.

The AI Operator Bootcamp market-analysis lessons are not in this vault yet. The method below is the current teaching from Market Finder, Sold Properties, SiftMap, Wednesday market analysis, closed-deal pipeline work, and the live operator asks. When those lesson transcripts land, this page gets updated. People can still ask the questions now.

## Philosophy
Market analysis exists to put marketing budget where investor deals already move, then to build a list that can still produce the next deal.

- **Markets first, lists second.** One county and one property type to a farm before stacking shiny lists.
- **ZIPs, then neighborhoods.** A county median hides good pockets. Dead zones hide inside a good ZIP. Farm about five ZIPs, then the neighborhoods inside them.
- **Unique buyers, not raw count.** One LLC closing many houses is a portfolio. Many unique investors means there are people to sell a contract to.
- **Demand Score is density.** Unique investor buyers divided by property count, shown as a percent and compared with the county (`vs_county`). High Demand Score alone is not the farm. The farm also needs opportunity and the value band.
- **Off-Market Investor Score is a county add-on.** When the county has it, count the 40-100 band and Sold Properties accuracy in that band. When it does not, say the add-on is off.
- **Two exits.** Wholesale needs unique investor buyers. A flip or retail exit needs homes sold, days on market, and inventory that can move. Say both.
- **Stay in the value band** unless they opt into a cheaper or luxury pocket. A high-activity ZIP below the band is a different play.
- **Sale-time facts and today's snapshot stay separate.** What the house looked like when it sold is Sold Properties. What it is today is SiftMap.
- **Their closed deals are ground truth.** When they share closings, line those deals up against the farm. Keep the buy box that already produces their deals, and point them at farm ZIPs and lists they are not getting in front of. Details: [[datasift/closed-deal-alignment]].
- **Doors per deal comes after the farm.** Rank distressor lists inside the farm and the buy box. A deeper doors-to-deal pass ranks every single distressor and every combination, not only the stacks that already sold. Details: [[datasift/market-opportunity]].
- **Evidence over aura.** Copy the pull. Name the window, the type, and every missing number. Do not invent a rank, a unique-buyer count, or their buy box.

## Ask the property type first
If they ask for analysis and never name a type, ask once: single family only? Recommend yes. Land and condos stay out unless they name them. Those are separate strategies. If they want both single family and land, run two analyses. Do not blend the counts. Mobile and townhouse: ask in the same question. Do not add them silently.

If they already said single family, condos, or land, do that type and do not ask again.

A county opportunity report that has to match a residential investor mix uses single family, townhouse, and mobile home, and still leaves condos and land out. Say that mix when that report is the ask. Do not silently switch a single-family farm to that mix.

## Which screen answers which question
| Question | Where the fact lives |
|---|---|
| Where investors have been buying, DOM, inventory, median value | Market Finder. Always the last six completed months. |
| What a house looked like when it sold: type, beds, baths, sqft, year built, equity, distressors, score at sale, sale amount of **that** recorded sale | Sold Properties. |
| Sales older than Sold Properties, or any window Sold Properties does not have, including 9 months | SiftMap last-sale search. SiftMap is searching sales. |
| What the house is **today**: owner, equity, estimated value, lists | SiftMap search. Snapshot. |
| Prior purchase, resale, mortgage, full sale history | SiftMap detail, History. Opening a property not already in the account or opened this month spends usage. |
| Unique investor buyers | SiftMap last-sale History over 12 months. Count distinct buyers. Never repeat the names. |
| Their own closings vs the farm | Their closed-deal list, then SiftMap detail on those addresses. [[datasift/closed-deal-alignment]] |
| What exists now vs what sold, singles and combinations, doors per deal | Current SiftMap / Market Finder inventory, Sold Properties investor sales. [[datasift/market-opportunity]] |

Sold Properties only goes back six months, and it is typically a month behind. It indexes the month prior and the five months before that, because nationwide sold data has to finish updating before the models can back-test. Read the live month list. Use only months that list returns. If they ask for nine months of Sold Properties, use every available month and say the actual dates. Do not invent a seventh month.

Market Finder does not take a custom date range. Say the six-month window.

SiftMap search is how the property sits today, except History for transactions and mortgages. Do not use today's estimated value, equity, or distress flags as the criteria the house had when it sold. Those sale-time facts are Sold Properties. Sale price of a past deal, and the buy before a flip resale, are History.

## Best ZIP
Raw investor-transaction count is not the best ZIP. One buyer closing many houses is a portfolio, not more demand.

A strong ZIP has both exits a wholesaler needs:
- **Wholesale demand:** many **unique** investor buyers, plus investor transactions. High unique buyers means there are people to sell the contract to.
- **End-buyer demand:** homes sold, lower days on market, and inventory that can actually move. High unique investors with slow DOM means the flipper may buy and then sit.

Also keep the ZIP inside the value band. Current teaching uses the middle **80%** of estimated value (this moved from 60% in 2026). Weight each ZIP by inventory, or by property count when that was pulled, then take the 10th to 90th percentile of that distribution. Round the band outward. A ZIP just under a count-based floor can still be the highest-demand ZIP in the county. A high-activity ZIP below the band is a different play: auction, tax sale, or a cheaper pocket. Say that. Do not crown it first unless they opt in. A ZIP far above the county and state median is a niche with a smaller buyer pool.

Look at ZIPs one at a time. A county median hides good ZIPs. Then look at neighborhoods inside the ZIPs that survive. Rank about the top five as the farm, not the whole county. Filter geography is the top in-band ZIPs, not the top raw-demand ZIPs.

Market Finder returns investor transactions, homes sold, DOM, inventory, and median value. It does not return a unique-buyer count. Sold Properties sale rows used by the team drop buyer names, so that table cannot count unique buyers either. Unique buyers come from SiftMap sale History on the last 12 months of sales: count distinct buyers, never repeat the names. Thread LLCs that share a core name. If that count was not pulled, say unique-buyer demand is missing. Do not treat raw transactions as unique demand. Neighborhoods with fewer than 6 investor transactions in the Market Finder window are too thin to farm.

Very high investor activity also means more competition. No one number decides the ZIP.

## Buy box
A buy box is the property avatar investors actually bought, plus the situations that made those houses sell. It is a range, not averages. The answer it gives: market to this buy box, that is X records, it would have put you in front of X investor sales in the window, and there are X unique buyers to sell those deals to.

1. Sold Properties investor sales in the location, for the available months, on the property type from the ask.
2. **Avatar.** Year built is the average plus or minus 25 years, and nothing built in the last 10 years. Value is the middle 80% band. ZIPs are the farm. Sqft (10th to 90th percentile) and how long the seller owned it before the sale (`prev_ownership_months`) are shown but usually not filtered. Leave beds and baths out unless they ask.
3. **Buckets.** The REISift base presets, mutually exclusive, worked top to bottom:
   - **Vacant:** vacant, whatever else is on it. The other buckets exclude vacant.
   - **Stacked:** two or more distress lists with 30%+ equity, not vacant.
   - **Ouchies:** exactly one distress list, not vacant.
   - **Equity only:** 30%+ equity and no distress list, not vacant. Also reports how many of those sales had Off-Market Investor Score 40+.
4. **AI Score breakdown.** Investor sales by Off-Market Investor Score band (80-100, 60-79, 40-59, 20-39, 0-19, and 40+ total) from Sold Properties. Record counts per band only when the county has the score. 20-39 still sells, but holds about as many properties as 40-100 with far fewer investor sales. Work niche combinations and 40+ first; scale into 20-39 only by combining it with distressors or Visual Distress AI score.
5. **Combo niches.** AND pairs of situations (for example Absentee AND High equity), fewest doors per sale first. These live inside the single lists and are the hyper-focus lists.
6. **Single situations.** Each distressor or equity flag alone, overlap included, ranked from fewest doors per investor sale to widest.
7. **Data priority pyramid.** A cumulative OR from the tightest evergreen situation outward, showing cumulative records (% of avatar), investor sales captured, doors per sale, and unique buyers.
8. Every list comes back with its exact SiftMap search, so the buy box can become a preset later. Saving the preset is Quinn, and that skill is not built.

Fewer doors per sale is not automatically better. A list still needs volume to produce deals, and at a 35-50% contact rate you only reach a third to half of the sales in it. Give the tightest lists the most attention and the highest-contact channels, and let the larger lists generate volume.

Event situations (foreclosure filings, probate, lis pendens) drop off once the house sells, so today's records undercount six months of them and their doors per sale reads low. Work them as their own hot list. Free and clear and high equity never overlap: DataSift puts a house in one or the other.

When they share closed deals, also build the buy box from **their** closings: year built, sqft, years owned, and the value range those deals actually sat in. The recommended dataset keeps the houses they already close and adds the farm they are not working. [[datasift/closed-deal-alignment]]

Four different buy-box numbers stay separate:
- This method: Sold Properties avatar, buckets, AI Score breakdown, combo niches and pyramid, with SiftMap records per list.
- Market Finder Calculate: the product's recommended ranges and match percent.
- Their closed deals: the ranges their own closings sat in.
- Doors per deal: distressor combination, properties left divided by investor sales. That is the Doors to Deal skill, not a buy box.

The account's own converting leads are a fifth number. That is Records, not Sold Properties. See [[datasift/lead-management]].

## Closed deals, when they share them
Market analysis without their deals still ranks the farm. Market analysis with their deals is a pipeline alignment:

1. Run the farm the usual way.
2. Place each closing on a ZIP and neighborhood.
3. Show where their deals landed vs the in-band farm. Closings outside the farm are a pocket they already know. Farm ZIPs with no closings are deals they are not getting in front of.
4. Build the buy box from their closings, then reconcile it with the market buy box and the value band.
5. If they also share leads, rank those leads against the same farm. That is pipeline, not a board-hygiene audit.

Full rules: [[datasift/closed-deal-alignment]]. Do not invent their closings. If they did not share deals, say the overlay is missing.

## Doors per deal
Doors per deal is how many properties match a list right now, divided by investor sales in the window. Lower means fewer doors to market for each deal that landed.

The live Doors to Deal skill ranks **exact** combinations that already sold: those distressors and no others. A sale with only senior owner is a single. A sale with senior owner and high equity is that pair only. County and ZIP need more than 5 sales. Single family only.

A deeper pass, after the farm and inside the buy box, breaks down **every single distressor and every combination**, including pairs that have inventory now even if few sold. Rank current list size against investor deals. Keep each list's doors per deal as a list on its own, and say when a stacked work order only counts deals the earlier lists missed. The live skill is the short rank. The deeper matrix is [[datasift/market-opportunity]]. Neither number is a buy box.

## What flippers paid
"Average purchase price flippers paid" is the buy-side price, not the resale and not estimated value.

Find completed flips: SiftMap, investor transaction type flip, last-sale window they asked for (6 months, 9 months, or another span). Open History. Classify the chain. The flipper's purchase is the sale **before** they sold to the end buyer. Average those buy prices. Cost per square foot is that buy divided by living area.

Sold Properties investor `sale_amount` is what an investor paid on **that** investor purchase. Use it when they ask what investors paid to acquire. Do not use it as the flipper buy when the ask is flips that already sold to an end buyer: that recorded sale is usually the resale.

Wholesale, wholetail, and flip holds are on [[datasift/methodology-comps]]. A flip sold in the last six to nine months is the strongest signal. Bought and not yet resold is not a completed flip.

## Order of a full analysis
1. Type gate.
2. Market Finder for the county card and ZIP weather, six completed months, same property type.
3. Best ZIP using unique buyers over 12 months, investor transactions, end-buyer demand, and the property-weighted middle 80% value band.
4. If they shared closed deals, overlay those closings on the farm and build the buy box from their deals.
5. Sold Properties on those ZIPs for the available months: sale-time criteria and combination rank.
6. Buy box: avatar ranges, the four buckets, the AI Score breakdown, combo niches, single situations by doors per sale, and the pyramid, each with records, investor sales, and unique buyers. Reconcile with their closed-deal buy box when that exists.
7. Deeper doors to deal on the farm, inside the buy box: singles and combinations.
8. If they asked flips or what flippers paid, SiftMap for that window, then History for the buy leg.
9. If they shared leads, rank those leads against the same farm.
10. Say every window, every type, and every missing number.

Infer the screen from the question. They do not have to say "Sold Properties" or "Market Finder."

A market opportunity report is the county canvas of current distress inventory, what actually sold, and which singles and combinations take the fewest doors per deal. It does not replace the ZIP farm. [[datasift/market-opportunity]]

## Lead and sales use the same facts
Lead management ranks the account's leads against these ZIPs and audits In My Records for deals the account already had and lost. Acquisitions uses flipper buy price, ARV, and as-is from comps. Dispositions uses unique cash buyers and DOM so the contract can actually exit. Details: [[datasift/lead-management]], [[datasift/acquisitions]], [[datasift/dispositions]].
