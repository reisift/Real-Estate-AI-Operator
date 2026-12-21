---
type: feature
see_when:
  - market finder
  - sold properties
  - back testing
  - market research
  - market analysis
  - where to market
  - best zip codes
  - best zips
  - buy box
  - prediction rate
  - top patterns
  - list hit
  - investor transactions
---
# Market Finder and Sold Properties

Map: [[datasift/features/index]]

Two research tools that answer "where should I market?" before you spend money. They are two products. The API puts both under `GET /api/internal/market-finder/` on `https://apiv2.reisift.io`. Sold Properties is the `back-testing/` routes under that prefix. The developer portal still titles those routes "back testing."

**Market Finder** shows investor activity by state, county, zip and neighborhood, next to home values, days on market and homes for sale. Calculate turns past investor deals into a buy box and opens it in SiftMap.

**Sold Properties** shows what has already sold in an area: what investors bought, what those houses had in common, the address of each sale, and which ones were already in your account. That last tab is a good way to find deals you had and lost.

## How a company uses them
The method is [[datasift/methodology-market-analysis]]. Infer the screen from the question. They do not have to name Market Finder or Sold Properties.

1. Ask single family only if they did not name a property type. Land and condos stay out unless named.
2. Open the county in Market Finder. That window is always the last six completed months.
3. Best ZIP is unique investor buyers plus investor transactions, and end-buyer demand (homes sold, DOM, inventory), inside the value band. Not raw count alone.
4. Open Sold Properties for those zips. Sold Properties only has six months, typically a month behind. Read the live month list. Sale-time criteria live here.
5. A window Sold Properties does not have, including nine months, is a SiftMap last-sale search.
6. Build the buy-box filter in SiftMap and pull the list. Marketing spend follows the list, not the research screen.
7. If they share closed deals, overlay those closings on the farm. Keep the buy box that already produces their deals, and point them at farm ZIPs they are not getting in front of. [[datasift/closed-deal-alignment]]
8. After the farm, rank distressor singles and combinations by doors per deal inside the buy box. [[datasift/market-opportunity]]

A dispositions or acquisitions lead uses the same screens for a different question. Market Finder picks the farm. Sold Properties checks sale-time criteria. History on SiftMap is the flipper's buy price. In My Records shows sales the account already had.

## How we teach it
The help articles below are the class: what each number on the screen is, and the market-analysis walkthrough. Teach [[datasift/methodology-market-analysis]]. An investor transaction is a company buying from a person. Company-to-company sales are not counted. Very high investor activity also means more competition. No one number decides the market.

Three numbers stay separate when you say them out loud:

- A **SiftMap count** is how many properties match a filter right now. `map-search`.
- **Market Finder** is where investors have been buying, and what share of the county sits inside the recommended buy box.
- **Sold Properties** is the sales that already happened, the score and distressor mix on those sales, and the addresses.
- **Doors per deal** is current list size divided by investor sales for that same list. The live Doors to Deal skill ranks exact combinations that already sold. A deeper pass ranks every single distressor and every combination. None of the three numbers above is that number.

## Where do our leads rank?

The `market-finder` summary shows at most 25 ZIPs. A lead outside that display still needs its actual rank. Use `read_dataset` with the county, state and the product the question needs. Name it when they named it. Infer it when they did not:

- `market-zips` collects the county's full Market Finder ZIP ranking for that product's six-month window.
- `sold-zips` uses the county ZIP list, **not Market Finder's sales numbers**. For `last_months: 6` it checks the latest six consecutive months available in Sold Properties. For specific dates use `months`. It reads investor transactions for the county and each ZIP under the same filters. The sum must match the county total. Counting the rows on the sale-address screen does not give this metric.

In `analyze_data`, set `dataset` to the leads, `join` to the market dataset, `on` to `zip` and `rank_by` to `investor_transactions`. The calculation ranks the full county, including ZIPs with no leads, then matches the qualifying properties. Ties share a rank (1, 2, 2, 4). Report the source, actual dates and comparison size. Say which rows couldn't be placed and why. Never fill in an unverified ZIP as zero.

## How the client calls them
Tool `datasift_account`. Client `clients/datasift_account.py`. One action per product. Do not hand-build these URLs in chat. The spec lists the query parameters as empty, so the client only sends names that were proven to change the result.

### `market-finder` — county and state, required. Add `property_types` when they named a type

| Call | Why a company needs it |
|---|---|
| `GET .../counties/?state=` | Turn "Wake, NC" into the county FIPS. County filters on this prefix are `fips`, not the county name. |
| `GET .../metrics/?fips=` | The county card: investor sales, prices, days on market, inventory, strength. Add `propertyTypes[]` to filter. Values are `single_family_residence`, `condo`, `townhouse`, `mobile_home`, `multi_family_residential`, `land_residential`. |
| `GET .../metrics/property-types/?fips=` | Whether that activity is houses, condos, or land. Land can make a county look busier than the houses are. |
| `GET .../paginated/?fips=&geo_group=zip` | The zip ranking. This is the "read zips one at a time" step. Same `propertyTypes[]` filter as the county card. `counties/zips/` is published and this action does not call it. |
| `GET .../counties/neighborhoods/?fips=` and `paginated` with `geo_group=neighborhood` | The same ranking one level down, for a midsize or small county. Names come from the neighborhoods route. Counts come from `paginated`. |
| `GET .../buy-box/recommendations/?fips=` | The Calculate button. Year built, value, beds, baths, and living area taken from past investor deals. |
| `GET .../buy-box/metrics/` | How many properties sit inside those ranges. `buy_box.match_percent` is that share. The same bound is sent twice (`year_built` low, then `year_built` high) because one key cannot carry both ends. |

`boundaries/` is published and this action does not call it. The heat-map shapes are the screen's job.

### `sold-properties` — state, and a county only when they named one

Leave `county` blank for a whole state, the way the Ohio chip works. A county pull adds `counties`. `states` is the 2-digit state FIPS from `GET .../states/`, not the letters `OH`.

| Call | Why a company needs it |
|---|---|
| `GET .../back-testing/filters/?product_type=INVESTOR` | The months the screen can show. Typically six months, a month behind. A pull with no `dates` comes back empty. The client sends every available month unless they name some. A longer window is SiftMap, not this route. |
| `GET .../back-testing/conversion/` | The cards: sales, investor sales, already on the DataSift list, and the list hit rate. |
| `GET .../back-testing/insights/` | Top patterns. Distressors, price, year, beds, baths, property type, and the investor-score bands. |
| `GET .../back-testing/properties/?limit=&page=` | The address table. Address, county, sale amount, sale date, investor score, and the distressors that are true. This is the route for "show me the houses." |

`product_type=INVESTOR` is the Investor tab. `ALL` is rejected. `is_in_my_records=true` is the In My Records tab. Buyer and seller names, mailing addresses, parcel numbers, and the property id stay off the result. The screen shows them. The agent does not repeat them.

Filters that change the sales total, and the words to pass, are on [[datasift/account-actions]]. A filter name the server does not know is ignored, so the client refuses one it has not proven. Investor score is a band on the result, not a filter you send.

## Good to know
- An investor transaction here is a company buying from a person. Company to company sales aren't counted.
- Very high investor activity also means more competition. No one number decides it.
- Sold Properties `sale_amount` is the recorded sale. For a completed flip that already sold to an end buyer, the flipper's purchase is the prior sale on SiftMap History.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/market-research/market-finder-overview|Market Finder Overview]]
- [[datasift/features/market-research/sold-properties-analyzing-transactions|Sold Properties: Analyzing Transactions]]
- [[datasift/features/market-research/how-to-market-analysis-steal-competitors-deals-and-make-more-money|How To: Market Analysis, Steal Competitors Deals, and Make More Money]]
<!-- end help articles -->
