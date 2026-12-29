---
type: feature
see_when:
  - siftmap
  - sift map
  - pull a list
  - pull a list of
  - comps
  - pull comps
  - cash buyer
  - cash buyers
  - auto add
  - polygon
  - siftmap pro
  - more filters
  - advanced geography
  - neighborhood
  - neighborhoods
  - in my account
  - already in my account
  - already viewed
---
# SiftMap

Map: [[datasift/features/index]]

SiftMap is a map of properties across the country. Search an area, filter down to what you would buy, and add those properties to your account. You can also overlay your own records on the same map.

## What people use it for
- **Pull a list.** Pick an area or draw around a neighborhood, set value range and property type, then use More Filters for equity, owner, years owned and distress.
- **Look up one property.** Owner, history, mortgage, liens and sale records.
- **Comp a house and see what investors pay.** See [[datasift/acquisitions]].
- **Find cash buyers.** Filter for recent investor purchases.
- **Watch for sales.** Save a filter for your own records that sold recently, so you stop marketing to people who moved on.
- **Search sales past Sold Properties.** Last-sale date can go back nine months or another span. Sold Properties cannot.

## Snapshot and History
A SiftMap search is how the property sits **today**: owner, equity, estimated value, lists, years owned now. History on the detail is the sale chain, prices, and mortgages. Criteria the house had **when it sold** (distressors, score, sqft, year built at sale) are Sold Properties, not today's search. What a flipper paid before selling to the end buyer is History, not estimated value and not the resale. Method: [[datasift/methodology-market-analysis]].

## More Filters

Open **More Filters**. Each section you set narrows the same search. They stack. Property types are the exception: picking several types includes any of them.

Save that stack from [[datasift/features/siftmap/creating-saved-filters-in-siftmap|Creating Saved Filters]]. **Auto Add** (Pro) pulls new matches by itself. New matches count toward property usage, so check the size of the filter first.

Every plan has SiftMap. **SiftMap Pro** is included on Expert and AI. On Professional and Business it is a $297/mo add-on, and without it the Pro sections are not in the app. **AI scores are not Pro.** They need the AI plan for the counties that were purchased.

Sources: [[datasift/features/siftmap/getting-started-with-siftmap]], [[datasift/features/siftmap/siftmap-pro]], [[datasift/features/siftmap/understanding-system-generated-lists-in-siftmap]].

| More section | Plan | What you set |
|---|---|---|
| **Property Details** | All | Square feet, year built, units, vacant yes / no / any. Beds, baths (including unknown), and property type sit on the main search |
| **Lot Details** | All | Lot size. Getting started files this with property details; the app gives it its own section |
| **Owner Details** | All | Absentee, absentee in-state, owner type (individual or business), cash buyer, years owned |
| **Extra owner fields** | Pro | Age, how many properties they hold, more than one owner on title, PO box, investor flag |
| **Financial Details** | All | Estimated value, equity dollars and percent, assessed value, suggested rent, private lender. Last sold date and a minimum sale price live here, not under MLS. A $1,000 minimum drops family and entity transfers |
| **MLS Filters** | All | Status, including Not Listed, days on market, listing price, MLS sold date |
| **Foreclosure Filters** | All for the broad status | Pre-foreclosure, foreclosure, auction, REO. For auctions, set status Auction and a date still in the future |
| **Notice type** | Pro | Lis pendens, notice of default, notice of foreclosure, final judgment, court order. Pick a notice type together with a foreclosure status |
| **Homeowner and Property Distressors** | Pro | The distress list below. Other plans get the prospect lists, not this section |
| **Advanced Geography** | Pro | Include or exclude ZIP codes and neighborhoods |
| **In my account** | Pro | Show only records already in the account, or exclude them. Can narrow by list. A funnel on a parcel means you already have it. Exclude to pull the next set after the first 10,000. Viewing a property you don't have uses 1 property usage; one already on Records is free. [[datasift/features/credits-and-usage/index]] |
| **Data Details** | Pro | Marked Pro in the app. The help articles do not name the fields inside it |
| **Already Viewed** | All | Properties whose detail was opened this month |
| **AI score** | AI plan | Not a Pro section |

Prospect lists on every plan: absentee, owner occupied, free and clear (100% equity), high equity (30–99%), low equity (0–20%), negative equity, pre-foreclosure, foreclosure. Quick resale means owned 1–18 months.

### Pro distressors

Tired landlord means absentee, owned 15 or more years, and high equity. Estate and heirs means the owner of record died and the estate or heirs hold it. Zombie: Vacant = Yes under Property Details, plus each pre-foreclosure distressor.

Senior owners, vacant, probate, pre-probate, tired landlord, estate and heirs, obituary, lis pendens, notice of default, notice of foreclosure, final judgment, court order, divorce, bankruptcy, tax delinquent, state tax lien, federal lien, HOA lien, other lien, inheritance, low income, eviction, short-term loan.

### Stacks the help center teaches

Absentee and estate and heirs. Estate and heirs on vacant land, with or without multiple owners, or with an obituary date range. Zombie, as above. Auction preset plus status Auction plus a future auction date. A notice date only works with a notice type and a status. Sold records use last sold date under Financial Details. Flips are that date plus investor transaction type flip, not MLS status alone.

## For the AI team

One `map-search`. Keys from sections the account has go in the same `filters` object. Spoken shortcuts are on [[datasift/account-actions]]. Full key list: `map-filter-keys`. Do not invent a key for Already Viewed. If the ask needs a Pro section, say it needs SiftMap Pro.

| Section | Keys |
|---|---|
| Property Details | `type_*`, `beds_*`, `bath_*`, `extra_sqft_*`, `extra_year_built_*`, `extra_units_*`, `extra_vacant` |
| Lot Details | `extra_acres_value_min` / `_max` |
| Owner, all plans | `extra_owner_absentee`, `extra_absentee_in_state`, `extra_owner_type`, `extra_cash_buyer`, `extra_years_owned_*` |
| Owner, Pro | `extra_owner_age_*`, `extra_properties_owned_*`, `extra_multiple_owners`, `extra_is_po_box`, `extra_owner_is_investor` |
| Financial | `value_min` / `value_max`, `extra_equity_percent_*`, `extra_estimated_equity_*`, `extra_assessed_value_*`, `extra_suggested_rent_*`, `extra_private_lender`, `extra_last_sale_date_min` / `_max` |
| MLS | `extra_mls_status`, `extra_days_on_market`, `extra_mls_listing_price_max`, `extra_sold_date_*` |
| Foreclosure status | `extra_foreclosure_status`, `extra_auction_date_*`, presets `preset_pre_foreclosure`, `preset_foreclosure`, `preset_auction`, `preset_bank_owned_reo` |
| Notice type / distressors (Pro) | `extra_foreclosure_notice_type` or `distressors_include` with `distressors_method: custom` |
| Geography (Pro) | `zip_codes`, `cities`, `neighborhoods`, `municipalities`, each with `_mode` |
| In my account (Pro) | `in_my_account_mode` `in` or `not_in` |
| Data Details (Pro) | `has_first_last_name`, `has_property_address` |
| AI score | `investor_off_market_score_min` / `_max` |

### Pro Advanced Geography: neighborhood

1. Set **one county and state** as the search area (`addresses` type `county`). A neighborhood is a filter inside that area.
2. In **More Filters → Advanced Geography → Neighborhood**, start typing the name. The choices come from `GET /api/internal/market-finder/counties/neighborhoods/?fips=` for that county. They match the names in [[datasift/features/market-research/index|Sold Properties]] exactly.
3. `map-search` accepts `county`, `state` and `neighborhood`. One match sets `neighborhoods` as a JSON string and defaults `neighborhoods_mode` to `include`. Several matches are a list of names, not a count. Ask which one, keep the other filters, then search with the selected name. If nothing matches, check spelling and county. Never substitute a county total.

## Tips from the Bootcamp
- Draw around the parts of town you actually want, instead of pulling the whole county.
- Combine signs of distress with equity and a value cap. A narrow list you finish beats a big list you don't.
- Tag what you add, such as "hot focus", so you can find that pull again.

A company uses this to build the list after Market Finder and Sold Properties pick the farm. Teach the More Filters table above, then pull.

`map-search` counts. `POST https://map.reisift.io/properties/search/` with `limit: 1`, answer `total`. `map-find` is one address (`/properties/search-autocomplete/`). `map-detail` opens `/properties/detail/{id}/` and spends usage. `map-filters` and `add-from-map` are `/filters/` and `/properties/add-properties/`. `map-filter-keys` is the local key list, not an HTTP call. Read it before building a filter. This is not Market Finder and not Sold Properties. Those are `/api/internal/market-finder/`.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/siftmap/getting-started-with-siftmap|Getting Started with SiftMap]]
- [[datasift/features/siftmap/siftmap-pro|SiftMap Pro]]
- [[datasift/features/siftmap/creating-saved-filters-in-siftmap|Creating Saved Filters in SiftMap]]
- [[datasift/features/siftmap/how-to-update-and-manage-your-recently-sold-records|How To: Update and Manage Your Recently Sold Records]]
- [[datasift/features/siftmap/understanding-system-generated-lists-in-siftmap|Understanding System-Generated Lists in SiftMap]]
- [[datasift/features/siftmap/how-to-find-cash-buyers-using-siftmap|How to Find Cash Buyers using SiftMap]]
- [[datasift/features/siftmap/how-to-pull-comps-using-siftmap-in-datasift|How to Pull Comps Using SiftMap in DataSift]]
<!-- end help articles -->
