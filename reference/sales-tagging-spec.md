# Sales Tagging Spec — Canonical Reference

**Owner:** DataSift data team (ported from internal ClickUp spec)
**Consumers:** `real-estate-comping` skill, `siftmap-buyer-finder` skill, any agent that classifies sale transactions
**Effective:** April 2026

---

## Why this file exists

This is the **canonical definition** of how Florida Cash Real Estate classifies sale transactions as investor vs. traditional, and how we label investor transactions as WHOLESALE / WHOLETAIL / FLIP / RENTAL.

It is a 1:1 port of the DataSift data team's internal sales-tagging spec so that:
- Underwriting comps classify transactions the same way DataSift flags them
- Lead lists pulled from DataSift align with the comping skill's wholesale/ARV math
- When the data team updates the spec, everything downstream inherits

These tags are **computed by the data team inside the DataSift database**. They are NOT exposed on the SiftMap API response. Any agent using SiftMap data must **replicate this logic in code** against the raw `sale_history` array.

---

## Tag Definitions

### 1. Buyer Type

**INSTITUTIONAL_BUYER** — Applied if the buyer's name contains government, religious, financial, nonprofit, or institutional iBuyer terms. These buyers operate at a scale that distorts PPSF and must NOT be used as wholesale or ARV comps.

Keyword list (case-insensitive substring match on `buyer_name`):

*Government / municipal:*
`CITY OF`, `COUNTY OF`, `STATE OF`, `GOVERNMENT`, `HOUSING AUTHORITY`, `HUD`, `SECRETARY OF HOUSING`, `SECRETARY OF VETERANS AFFAIRS`

*Banks / servicers:*
`BANK`, `DEUTSCHE BANK`, `US BANK`, `WELLS FARGO`, `CARRINGTON`, `NEWREZ`, `SPECIALIZED LOAN SERVICING`, `NATIONSTAR`, `MR COOPER`, `CHASE`, `CITIBANK`

*GSE / agency:*
`FANNIE MAE`, `FREDDIE MAC`, `FEDERAL NATIONAL MORTGAGE`, `FEDERAL HOME LOAN`, `GINNIE MAE`

*Religious / nonprofit:*
`CATHOLIC`, `CHURCH`, `CHARITABLE`, `FOUNDATION`, `MINISTRY`, `DIOCESE`

*Fund / trust co (institutional, not family trust):*
`FUND`, `TRUST CO`, `TRUST COMPANY`

*iBuyers (active 2026):*
`OPENDOOR`, `OFFERPAD`, `HOMEVESTORS`, `WE BUY UGLY HOUSES`, `SUNDAE`, `HOMELIGHT`, `KNOCK`, `ORCHARD`, `FLYHOMES`, `RIBBON`, `HOMEWARD`, `EXPRESS HOMEBUYERS`, `MARKETPRO`

*iBuyers (defunct but in historical records):*
`ZILLOW HOMES`, `ZILLOW OFFERS`, `REDFINNOW`, `REDFIN CORPORATION`

*SFR REITs (institutional rental operators):*
`INVITATION HOMES`, `PROGRESS RESIDENTIAL`, `TRICON RESIDENTIAL`, `AMERICAN HOMES 4 RENT`, `AMH `, `FIRSTKEY HOMES`, `MAIN STREET RENEWAL`

**CORPORATION_BUYER** — Applied if the buyer is a corporate entity AND not tagged INSTITUTIONAL_BUYER.

Detection (case-insensitive regex on `buyer_name`):
`LLC`, `L\.L\.C`, `INC`, `CORP`, `CORPORATION`, `LP`, `LLP`, `LLLP`, `PARTNERSHIP`, `PROPERTIES`, `HOLDINGS`, `INVESTMENTS`, `REALTY`, `CAPITAL`, `TRUST` (as a TRUST entity, not surname match), `ET AL`

---

### 2. Family Relationship

**INTERFAMILY** — Applied if:
- Seller's last name(s) match the buyer's last name(s), OR
- `document_type = 40` (official interfamily transfer — set by the data team, surfaced via the API sweep filter `extra_is_last_sale_interfamily`)

Last-name extraction: split buyer_name and seller_name on commas and spaces, take the first token of each comma-segment as surname. Any surname appearing in both buyer and seller = interfamily match.

---

### 3. Resale Tags (based on resale timing)

If the buyer of a property later resells it, the **acquisition transaction** (the buy-side) is tagged based on the time gap to the next resale:

| Tag | Time between acquisition and resale |
|---|---|
| **WHOLESALE** | 0–3 days |
| **WHOLETAIL** | 4–60 days |
| **FLIP** | 61–540 days |
| **RENTAL** | >540 days, OR a corporation still owns it >540 days without resale |

**Entity-matching rule:** The tag applies only if the buyer of the first transaction and the seller of the subsequent transaction are **the same entity** (same name OR individual + their own LLC). This intentionally captures the common pattern of an investor parking a property in an LLC before the real resale — the LLC-parking leg is non-arms-length, but the chain still counts.

**Tag placement:** The tag lands on the **buy-side transaction** (the one where the investor acquired the property), not on the resale. The resale gets blank tags because it's already classified via the prior leg.

---

### 4. MLS

**MLS** — Applied if the property was listed in MLS during the transaction period. Valid MLS status values: `Active`, `Contingent`, `Pending`, `Unknown`, `Sold`, or certain `Fail` records.

Detection: look at `mls_history` for any status event whose `status_date` falls within ±30 days of the `sale_date`.

---

### 5. Activity-Based

**INVESTOR_ACTIVITY** — Applied to a buyer who has **3 or more sales tagged WHOLESALE / WHOLETAIL / FLIP per year**.

> ⚠️ **Not computable via the SiftMap API.** This tag requires cross-property buyer search, which the SiftMap API does not support. The DataSift data team computes this internally. External consumers (e.g., the comping skill) should **NOT** attempt to compute INVESTOR_ACTIVITY — it is out of scope.

---

### 6. `is_investor_sale` — Composite Flag

A sale is flagged `is_investor_sale = True` when ALL of the following hold:

- Transaction is **arms-length** (not interfamily, not `document_type = 40`)
- Buyer is tagged as one of: `CORPORATION_BUYER`, `WHOLESALE`, `WHOLETAIL`, `FLIP`, `INVESTOR_ACTIVITY`
- Buyer is **NOT** tagged as: `INSTITUTIONAL_BUYER`, `INTERFAMILY`

---

## Example Tagging Logic

| Seller | Buyer | Sale Date | Arms-length? | Tags | is_investor_sale |
|---|---|---|---|---|---|
| John Smith | **City Bank** | 2025-01-01 | Arms | [INSTITUTIONAL_BUYER] | ❌ |
| Adam Johnson | **Mary Johnson** | 2025-01-01 | Arms | [FLIP, INTERFAMILY] | ❌ |
| Mary Johnson | Ashley Young | 2025-06-01 | Arms | [ ] | ❌ |
| Jane Doe | **ABC Properties LLC** | — | Arms | [CORPORATION_BUYER] | ✅ |
| Bob Lee | **Will Smith** | 2025-01-01 | Arms | [WHOLESALE] | ✅ |
| Will Smith | Adam Lambert | 2025-01-02 | Arms | [ ] | ❌ |
| Wayne Rooney | **Luke Show** | 2025-01-01 | Arms | [WHOLETAIL] | ✅ |
| Luke Show | Harry Neville | 2025-02-01 | Arms | [ ] | ❌ |
| Mike Ross | **Elvis Presley** | 2025-01-01 | Arms | [FLIP] | ✅ |
| Elvis Presley | Micah Richards | 2026-01-01 | Arms | [ ] | ❌ |
| Marko Roys | **Homes Investments** | 2023-01-01 | Arms | [CORPORATION_BUYER, RENTAL] | ✅ |
| Homes Investments | Robert Luis | 2025-01-01 | Arms | [ ] | ❌ |
| Oliver Stone | **QRS Investments** | 2023-01-01 | Arms | [CORPORATION_BUYER, RENTAL] | ✅ |
| John Smith | **Tyler Austin** | 2025-01-01 | Arms | [FLIP] | ✅ |
| Tyler Austin | **Tyler Estate LLC** | 2025-01-15 | Non-Arms | [CORPORATION_BUYER, FLIP] | ❌ |
| Tyler Estate LLC | Green Wood | 2025-07-01 | Arms | [ ] | ❌ |

---

## Consumer Contract

Any skill or script consuming this spec MUST:

1. Read buyer_name, seller_name, sale_date, sale_price from `sale_history` for each property
2. Apply INSTITUTIONAL_BUYER and CORPORATION_BUYER detection via name regex / keyword match
3. Apply INTERFAMILY via last-name overlap (or API filter at sweep time)
4. Iterate consecutive sale pairs (oldest → newest) to apply WHOLESALE / WHOLETAIL / FLIP / RENTAL to the acquisition transaction
5. Honor the entity-matching rule so LLC-parking legs are threaded correctly
6. Skip INVESTOR_ACTIVITY (data-team-internal only)
7. Never invent tags that aren't in this spec

Canonical Python implementation: `/sessions/modest-sweet-albattani/mnt/.claude/skills/real-estate-comping/scripts/tag_classifier.py`

---

## Change log

- **2026-04-21** — Created. Ported from DataSift ClickUp spec. Added iBuyer / SFR REIT expansions to INSTITUTIONAL_BUYER keyword list. Flagged INVESTOR_ACTIVITY as out-of-scope for API consumers.
