---
type: feature
see_when:
  - property usage
  - credits
  - credit
  - usage limit
  - 402
  - out of usage
  - auto-use
  - auto top-up
  - free limit
---
# Property usage and credits

Map: [[datasift/features/index]]

Every plan includes a monthly allowance of property data, called Property Usage. One property is one use, however many times you click on it.

## What counts and what doesn't
| You do this | It uses |
|---|---|
| Open a property's details in SiftMap that is **not** in your account | 1 |
| Open it again the same month | 0 |
| Open a property in SiftMap that **is already in your account** | 0 |
| Add a property you haven't viewed this month | 1 |
| Add one you already viewed this month | 0 |
| Add one that is already in your account | 0 |
| Upload a file with new addresses | 1 for each new address |
| Update properties already in your account | 0 |
| Move around the map, filter, count, preview | 0 |
| Tasks, notes, tags, sequences, boards | 0 |

**The short version: if the property is already on your Records page, it's free.** View it in SiftMap, add it again, or update it, and nothing is charged. SiftMap Pro can show only the records in your account, or leave them out, so you can see what a pull will cost before you make it.

Two exceptions to watch:
- Records added before about January 2026 may be missing the DataSift property ID that links them to SiftMap. Those can count as new. Adding them again from SiftMap links them.
- Skip tracing, direct mail and the Visual Distress Score spend **credits**. That is separate from property usage.

## Monthly allowance
| Plan | Free properties a month | Each one after that |
|---|---|---|
| Professional | 10,000 | $0.03 |
| Business | 25,000 | $0.02 |
| Expert | 50,000 | $0.015 |
| AI | 100,000 | $0.01 |

It resets on the 1st. Unused usage doesn't roll over.

## If you run out
Anything that needs new property data pauses, including the API your AI team uses. The rest of the account keeps working. In Settings > Credits you can turn on **auto-use** (spend credits past the limit) and **auto top-up** (buy credits when low). The owner, Super Admins and Admins can change those.

## For the AI team
`usage` is `POST /api/internal/upload/usage/`. The documented `GET /api/internal/account/details/` returns 401 for this key, so the client does not use it. `usage-history` is `GET /api/internal/property-usage/history/`. `map-search` and `map-find` are free. `map-detail` and `add-from-map` spend usage. `skip-trace` and `visual-distress` spend credits. Out of usage stops the pull unless Auto-use is already on. Agents cannot turn Auto-use on. `credits/settings` is refused.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/credits-and-usage/understanding-property-usage|Understanding Property Usage]]
- [[datasift/features/credits-and-usage/buying-credits|Buying Credits]]
<!-- end help articles -->
