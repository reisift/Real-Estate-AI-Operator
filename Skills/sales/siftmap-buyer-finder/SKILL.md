---
name: siftmap-buyer-finder
description: >
  Build a ranked cash-buyer list around a subject property using the DataSift SiftMap
  Python client — no browser required. Runs a single investor-transaction sweep across
  flip, wholesale, and wholetail transactions in the zip, classifies each buyer by their
  exit strategy (long-term hold, flipper, wholesaler, BRRR), and ranks by volume and
  $/sqft. Optional Sunbiz drill-down pulls LLC officers and registered agents for
  Florida entities so the dispositions team can skip straight to the human behind the
  LLC. Trigger for: "find buyers", "build a buyer list", "who's buying in the area",
  "pull cash buyers", "SiftMap buyer search", "find buyers for [address]", "buyers in
  [zip]", "who is [LLC name]", or any request for an outreach list of active investors.
  This skill is pure buyer intelligence — it does NOT produce ARV or comp values. For
  comping, use the real-estate-comping skill.
---

# SiftMap Buyer Finder

Identify and rank the cash buyers actively acquiring in a target submarket. The output
is a **dispositions-ready contact list** — entities, strategies, recent activity, price
ranges, and (for Florida) the human contact paths behind each LLC.

**This skill does not comp.** Comps (ARV, As-Is, Wholesale Anchor) come from the
`real-estate-comping` skill. This one is strictly about *who* is buying.

---

## Prerequisites

- `Shared/clients/siftmap_api.py` (uses `reisift_auth.py` under the hood for session cookies)
- Subject address or target zip + county (FIPS + name)
- Property type (SFR / MFR / Mobile Home / Townhouse) — defaults to SFR if unspecified

No DataSift login prompt is needed — credentials are handled by `reisift_auth.py`. If
auth is expired, the client raises `AuthExpiredError` and the Slack notifier stub
alerts Tyler to re-login.

---

## Workflow

1. **Confirm inputs with the user** — subject address + property type
2. **Resolve the zip and county** from the subject (autocomplete + first result is fine)
3. **Run the investor-transaction sweep** — one API call pulls flip + wholesale + wholetail
4. **Classify every buyer by strategy** using sale_history
5. **Aggregate and rank** by entity name
6. **(Florida only, optional)** Run Sunbiz drill-down on the top N LLCs
7. **Return the ranked buyer list** in the format below

---

## Step 1 — Resolve Zip and County

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "Shared" / "clients"))

from siftmap_api import SiftMapClient

smc = SiftMapClient()

# Resolve zip/county from address
suggestions = smc.autocomplete("606 W Yukon St Tampa FL")
subject = suggestions[0]
zip_code     = subject["zip"]
state        = subject["state"]
county_fips  = subject["county_fips"]
county_name  = subject["county_name"]
```

If autocomplete does not return county FIPS, fall back to a hard-coded lookup for
the FCRE active counties (Duval=12031, Orange=12095, Pinellas=12103, Hillsborough=12057,
Escambia=12033, Okaloosa=12091, Pasco=12101).

---

## Step 2 — Investor Transaction Sweep

One filter call pulls every flip, wholesale, and wholetail in the zip over the last
6 months. This single sweep surfaces every active investor buyer in the submarket.

```python
resp = smc.search_zip(
    zip_code=zip_code,
    state=state,
    county_fips=county_fips,
    county_name=county_name,
    filters={
        "extra_property_use": ["SFR"],  # or ["SFR", "MFR"] if needed
        "extra_investor_transaction_type": ["flip", "wholesale", "wholetail"],
    },
)

property_ids = [row["id"] for row in resp.get("data", [])]
```

Why these three in one sweep:
- **Flip** (≤18 mo buy→sell): flipper buyers, retail exit
- **Wholesale** (≤3 day buy→sell): wholesalers, another wholesaler or flipper on the buy-side
- **Wholetail** (≤6 mo buy→sell): light-lift buyers, retail as-is exit

The fourth investor transaction type — **Rental** (18+ mo held) — is pulled separately
in Step 4. Rentals don't produce a buy→sell pair inside the 6-month window, so grouping
them with the exit-strategy sweep distorts the classification. Keeping them separate
is cleaner.

Each transaction type surfaces a different buyer profile. Running flip/wholesale/
wholetail together and then classifying after gives a complete picture of active
transaction buyers in one call.

---

## Step 3 — Fetch Detail + Classify Every Buyer

```python
details = smc.comp_sweep_zip(
    zip_code=zip_code,
    state=state,
    county_fips=county_fips,
    county_name=county_name,
    filters={
        "extra_property_use": ["SFR"],
        "extra_investor_transaction_type": ["flip", "wholesale", "wholetail"],
    },
)

buyers = []  # flat list of {entity, strategy, property, $, date, ppsf, financing}

for detail in details:
    if detail.get("_error"):
        continue
    history = detail.get("sale_history") or []
    if len(history) < 2:
        continue

    sell_row = history[0]  # most recent — investor sold
    buy_row  = history[1]  # investor acquisition

    gla = detail.get("size") or detail.get("living_square_feet")
    buy_ppsf  = round(float(buy_row["sale_price"])  / float(gla), 2) if gla and buy_row.get("sale_price")  else None
    sell_ppsf = round(float(sell_row["sale_price"]) / float(gla), 2) if gla and sell_row.get("sale_price") else None

    txn_type = detail.get("investor_transaction_type")  # "flip" | "wholesale" | "wholetail"

    # The acquisition side — always an investor buyer
    buyers.append({
        "entity": buy_row.get("buyer_name"),
        "strategy": {
            "flip": "Flipper",
            "wholesale": "Wholesaler",
            "wholetail": "Wholetailer",
        }.get(txn_type, "Investor"),
        "address": detail.get("address"),
        "price": buy_row.get("sale_price"),
        "date": buy_row.get("sale_date"),
        "ppsf": buy_ppsf,
        "financing": "Cash" if buy_row.get("is_cash_sale") else "Financed",
        "role": "acquirer",
    })

    # The sell side — the NEXT buyer. For flips this is retail (owner-occupant),
    # for wholesales this is another investor, for wholetails it's typically retail.
    # Only keep investor end-buyers.
    sell_buyer = sell_row.get("buyer_name", "")
    is_investor_end_buyer = (
        txn_type == "wholesale"
        or _looks_like_entity(sell_buyer)  # LLC / INC / TRUST / CORP / LP / LLP
    )
    if is_investor_end_buyer:
        buyers.append({
            "entity": sell_buyer,
            "strategy": "Wholesale Buyer" if txn_type == "wholesale" else "Investor End-Buyer",
            "address": detail.get("address"),
            "price": sell_row.get("sale_price"),
            "date": sell_row.get("sale_date"),
            "ppsf": sell_ppsf,
            "financing": "Cash" if sell_row.get("is_cash_sale") else "Financed",
            "role": "end_buyer",
        })


def _looks_like_entity(name: str) -> bool:
    if not name:
        return False
    up = name.upper()
    return any(tag in up for tag in (" LLC", " INC", " CORP", " TRUST", " LP", " LLP", " HOLDINGS", " CAPITAL"))
```

---

## Step 4 — Portfolio Classifier (Active vs Dormant)

Portfolio buyers are graded with a two-state classifier applied on top of the
sweep data — we DON'T run a separate portfolio-only sweep. Every detail pulled
in Step 3 already has `owner_info.total_properties` populated, so we classify
from what we already have in hand.

**The rule (Tyler's spec, locked April 2026):**

- `total_properties > 3` AND `last_sale_date within 6 months` → **ACTIVE_PORTFOLIO**
- `total_properties > 3` AND `last_sale_date older than 6 months` → **PORTFOLIO_DORMANT**
- otherwise → no portfolio tag (regular strategy classification wins)

An ACTIVE_PORTFOLIO buyer = they own a stack AND they're buying right now.
That's a flipper or active accumulator at minimum — exactly the buyer we
want at the top of the dispositions list.

PORTFOLIO_DORMANT = they own a stack but haven't bought recently. Still worth
having on the list (they might be the right buyer for a specific property),
but they're not in "actively acquiring" mode.

```python
# The canonical implementation lives at:
# Acquisitions/Underwriter/scripts/buyer_finder.py

from buyer_finder import classify_portfolio, tag_classifier

# Standalone:
portfolio_tag = classify_portfolio(
    owner_info=detail.get("owner_info"),
    last_sale_date=detail["sale_history"][0]["sale_date"],
)
# → "ACTIVE_PORTFOLIO" | "PORTFOLIO_DORMANT" | None

# Bundled with primary strategy:
tags = tag_classifier(detail, txn_type, role)
# → {"strategy", "portfolio_tag", "portfolio_size", "absentee"}
```

> **Why not run a separate portfolio-filter sweep?** Past versions used
> `extra_properties_owned_min: 5` + `extra_last_sale_date_min` + `extra_collapse_by_owner`
> as a second API call. That still works as a discovery mechanism, but for the
> underwriting pipeline we get the same signal for free from the flip/wholesale/
> wholetail sweep's `owner_info.total_properties` field. One API call → every
> signal we need.

Reference payload (Okaloosa, FL, cutoff 2025-04-01) — live API call body:
```json
{
  "addresses": [{"search": "Fort Walton Beach", "state": "FL", "type": "city"}],
  "filters": {
    "type_single_family": true,
    "extra_properties_owned_min": 5,
    "extra_last_sale_date_min": "2025-04-01",
    "extra_collapse_by_owner": true
  }
}
```

```python
from datetime import datetime, timedelta

cutoff_date = (datetime.utcnow() - timedelta(days=365)).strftime("%Y-%m-%d")

resp_holders = smc.search_zip(
    zip_code=zip_code,
    state=state,
    county_fips=county_fips,
    county_name=county_name,
    filters={
        "type_single_family": True,
        "extra_properties_owned_min": 5,
        "extra_last_sale_date_min": cutoff_date,
        "extra_collapse_by_owner": True,
    },
)

# collapse_by_owner returns one row per unique owner, so no client-side dedup needed
holder_details = [smc.get_detail(row["id"]) for row in resp_holders.get("data", [])]

for detail in holder_details:
    history = detail.get("sale_history") or []
    if not history:
        continue
    latest = history[0]

    gla = detail.get("size") or detail.get("living_square_feet")
    ppsf = round(float(latest["sale_price"]) / float(gla), 2) if gla and latest.get("sale_price") else None

    owner_info = detail.get("owner_info") or {}
    portfolio_size = owner_info.get("portfolio_size") or owner_info.get("properties_owned")

    buyers.append({
        "entity": latest.get("buyer_name") or owner_info.get("owner_name"),
        "strategy": "Active Portfolio Investor",
        "address": detail.get("address"),
        "price": latest.get("sale_price"),
        "date": latest.get("sale_date"),
        "ppsf": ppsf,
        "financing": "Cash" if latest.get("is_cash_sale") else "Financed",
        "portfolio_size": portfolio_size,
        "role": "portfolio",
    })
```

Optional tightener: add `extra_absentee_owner: True` in dense urban zips where some
owner-occupant landlords show up in the results. A real buy-and-hold investor is
almost always absentee.

Why this beats the rental-transaction-type approach: someone can own a portfolio of 20
houses under 3 LLCs, an individual name, and a trust. The rental-type filter only
catches what SiftMap classifies as "rental" transactions; the portfolio-size filter
catches the operator regardless of ownership structure.

---

## Step 4b — Mine Portfolio Size from the Transaction Sweep

Every detail pulled in Step 3 already has `owner_info.portfolio_size` populated.
Before aggregating, tag any buyer whose entity already owns 5+ properties — they get
auto-promoted to Tier 1 even if they only had one deal in the sweep window, because
a 20-property landlord who just bought one more is a repeat buyer by definition.

```python
for b in buyers:
    if b.get("role") in ("acquirer", "end_buyer"):
        # Pull portfolio size from the detail we already have
        # (you'll want to keep a mapping of detail → entity → portfolio_size from Step 3)
        b["portfolio_size"] = b.get("portfolio_size")  # fill in from detail.owner_info
```

When aggregating in Step 5, use `max(portfolio_size)` across an entity's transactions
as the source-of-truth portfolio count.

---

## Step 5 — Aggregate and Rank

```python
from collections import defaultdict
from statistics import median

by_entity = defaultdict(list)
for b in buyers:
    if b.get("entity"):
        by_entity[b["entity"].strip().upper()].append(b)

ranked = []
for entity, txns in by_entity.items():
    prices = [t["price"] for t in txns if t.get("price")]
    ppsfs  = [t["ppsf"]  for t in txns if t.get("ppsf")]
    strategies = {t["strategy"] for t in txns}
    cash_count = sum(1 for t in txns if t.get("financing") == "Cash")
    portfolio_sizes = [t.get("portfolio_size") for t in txns if t.get("portfolio_size")]
    portfolio_size = max(portfolio_sizes) if portfolio_sizes else None

    ranked.append({
        "entity": entity,
        "deal_count": len(txns),
        "strategies": sorted(strategies),
        "primary_strategy": max(strategies, key=lambda s: sum(1 for t in txns if t["strategy"] == s)),
        "cash_ratio": round(cash_count / len(txns), 2),
        "price_range": (min(prices), max(prices)) if prices else None,
        "median_ppsf": round(median(ppsfs), 2) if ppsfs else None,
        "most_recent_date": max((t["date"] for t in txns if t.get("date")), default=None),
        "portfolio_size": portfolio_size,
        "addresses": [t["address"] for t in txns],
    })

# Priority ranking: most deals + cash-heavy + big portfolio + recent activity
ranked.sort(key=lambda e: (
    e["deal_count"],
    e.get("portfolio_size") or 0,
    e["cash_ratio"],
    e["most_recent_date"] or "",
), reverse=True)
```

Priority tiers for dispositions outreach (implemented in `buyer_finder._assign_tier`):
- **TIER_1_HOT:** 3+ deals OR portfolio ≥10. Active portfolio buyers who also
  clear the deal/portfolio thresholds auto-promote here.
- **TIER_2_WARM:** 2 deals OR portfolio 5-9, or any ACTIVE_PORTFOLIO entity
  that didn't make Tier 1.
- **TIER_3_COLD:** single-deal buyers, small portfolio, no portfolio tag —
  still useful for the list, lower urgency.

Portfolio size is the tiebreaker: an entity with 30 properties that only bought
once in the sweep window is still a Tier 1 buyer because they're a known repeat
acquirer. Ranking order: `deal_count` desc → `portfolio_size` desc → `cash_ratio`
desc → `most_recent_date` desc.

---

## Step 6 — Sunbiz Drill-Down (Florida Only, Optional)

SiftMap gives us entity names but not the humans behind them. For Florida LLCs, Sunbiz
(sunbiz.org) exposes:
- Officer names and addresses
- Registered agent (often the attorney or the principal)
- Formation date and annual report filings
- FEI/EIN and principal address

**Current status:** Sunbiz is not yet wired into `Shared/clients/` as a Python client.
When a Sunbiz drill-down is requested:

- **If** `Shared/clients/sunbiz_api.py` exists → import and call it
- **Else** → return the ranked LLC list with a note that Sunbiz research is a manual
  follow-up step, and include direct Sunbiz search URLs:
  `https://search.sunbiz.org/Inquiry/CorporationSearch/SearchResults?inquiryType=EntityName&searchNameOrder={ENTITY_NAME}`

A future iteration will fold Sunbiz lookups into the ranked output automatically.
Until then, Tier 1 entities get a clickable Sunbiz link in the output.

---

## Step 7 — Output Format

Return the buyer intelligence summary in this structure:

```
## Buyer List — [Zip / Submarket] (Sweep Date: YYYY-MM-DD)
Subject anchor: [full address]
Sweep window: last 6 months
Property type: [SFR / etc.]
Total unique buyer entities: X
Total transactions observed: Y

### Tier 1 — Hot Buyers (3+ deals OR portfolio ≥10, cash-heavy, recent)
Entity | Primary Strategy | Deals | Portfolio | Cash Ratio | Median $/SqFt | Price Range | Most Recent | Sunbiz Link

### Tier 2 — Warm Buyers (2 deals OR portfolio 5-9)
[same columns]

### Tier 3 — Cold / Single-Deal Buyers
[same columns]

### Strategy Breakdown (buyer count by primary strategy)
- Flipper: X
- Wholesaler: X
- Wholetailer: X
- Active Buy-and-Hold: X
- Investor End-Buyer: X

### Market Signals
- Average investor $/sqft acquisition: $XX
- Median days between acquisition and resale (flips only): X days
- Most active entity: [name] — X deals

### Notes & Flags
- Entities with unusual activity (large portfolio, rapid churn, distress)
- iBuyer / Opendoor activity (note separately — not a wholesale buyer)
- Wholesale daisy-chains (same property hit multiple times in 3-day windows)
```

---

## Key Reminders

- **Four investor transaction types**: Flip (≤18mo), Wholesale (≤3d), Wholetail (≤6mo), Rental (18+mo held)
- **One sweep is enough.** Pull Flip + Wholesale + Wholetail together and classify
  post-hoc with `tag_classifier()` — don't split into multiple API calls.
- **Portfolio classification is derived, not swept.** Use `classify_portfolio()`
  on `detail.owner_info.total_properties` + latest `sale_history[0].sale_date`.
  The threshold is `> 3` properties AND a sale within 183 days.
- `owner_info.total_properties` is the canonical field (falls back to
  `portfolio_size` / `properties_owned` on older payloads).
- The acquisition row (History tab row 2) is always an investor buyer; only keep
  the sell-side (row 1) buyer if it's a wholesale txn or the name looks like an
  entity — `_looks_like_entity()` handles the heuristic.
- Financing type comes from `sale_history[n].is_cash_sale` — same field as the
  comping skill reads.
- Sunbiz is Florida-only for now; non-FL states need a different SOS client per state.
- This skill does NOT produce ARV, As-Is, or Wholesale Anchor values — those
  belong to `real-estate-comping`.
- iBuyers (Opendoor, Offerpad, Zillow Offers) should be flagged separately —
  they are not wholesale buyers.
- **Canonical implementation:** `Acquisitions/Underwriter/scripts/buyer_finder.py`.
  That's what Step 4 of the pipeline calls. Don't duplicate the logic anywhere else.
