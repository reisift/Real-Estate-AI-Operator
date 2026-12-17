# Disclosure State Comping Framework (9-Step)

Use this framework for properties in disclosure states where sold prices are publicly recorded.

## Table of Contents
1. [Subject Property & Public Records](#1-subject-property--public-records) — subject dossier pull first
2. [Comp Set Tightening](#2-comp-set-tightening) — narrow-first waterfall (neighborhood → zip → county)
3. [Market Direction, Sentiment & Active Listings](#3-market-direction-sentiment--active-listings)
4. [Lot, Zoning & Land Characteristics](#4-lot-zoning--land-characteristics)
5. [Feature & Location Adjustments](#5-feature--location-adjustments)
6. [Basements & ADUs](#6-basements--adus)
7. [Comparable Sales — Three Comp Types](#7-comparable-sales--three-comp-types) — single sweep + `tag_classifier.py`
8. [Time & Size Normalization](#8-time--size-normalization)
9. [Final ARV Assembly](#9-final-arv-assembly)

---

## 1) Subject Property & Public Records

### Step 1a — Pull the subject dossier FIRST

Always call `SiftMapClient.get_detail(subject_id)` before any sweep. The dossier drives every filter downstream — if you sweep first you don't know what you're filtering for.

**Required fields off the detail response:**

| Field | Used for |
|---|---|
| `living_square_feet` | `extra_building_sqft_min/max` filter (±350 default) |
| `years_built` | `extra_year_built_min/max` filter (±15 default) |
| `bedrooms` / `bathrooms` | Feature-adjustment normalization |
| `neighborhood.name` | **Rung 1/2/3 geographic filter** (`neighborhoods` payload) |
| `subdivision` | Micro-pocket sanity check, cross-reference vs neighborhood |
| `property_use` | `type_single_family` vs `type_townhouse` vs `type_mobile_home` |
| `owner_info.total_properties` | Investor-owner detection (3+ = investor) |
| `absenteeOwner` | Investor-owner tiebreaker |
| `lot_sqrf`, `pool`, `flood_zone_type` | Feature adjustments |
| `sale_history[]` | Tag the subject's own history via `tag_classifier` |
| `mls_history[]` | DOM reconciliation + "currently listed" signal |

### Step 1b — Auto-gather & confirm from public records

- Lot size, living area (above-grade GLA), beds/baths, year built
- Parking (garage/carport/none), basement/ADU presence, pool, view, zoning, HOA

**Ownership & history:**
- Tax history, owner type (LLC vs individual)
- Recent sales, liens, permits (especially additions/garage conversions/ADUs/basements)

**Cross-check sources:**
- Local MLS, county assessor/recorder, permits
- Zillow/Redfin/Realtor.com, parcel GIS

**Flag discrepancies:**
- Example: Public records 1,300 sf vs MLS 1,500 sf
- Unpermitted additions, basement counted as GLA

**Legal/Physical constraints:**
- Zoning/HOA, historic district rules, floodplain
- Hillside overlays, lot coverage/FAR limits, easements

---

## 2) Comp Set Tightening

### Default Filter Block (applies to EVERY sweep — investor, retail, MLS)

| Filter | Default | SiftMap key | Never relax |
|---|---|---|---|
| GLA | subject_gla ± 350 sqft | `extra_building_sqft_min/max` | — |
| Year built | subject_year ± 15 years | `extra_year_built_min/max` | — |
| Sold date | last 6 months | `extra_last_sale_date_min` | — |
| Min sale value | $1,000 | `extra_last_sale_value_min` | ✓ always on |
| Interfamily transfer | excluded | `extra_is_last_sale_interfamily: false` | ✓ always on |
| Property type | match subject primary (SFR/TH/MH) | `type_single_family`, `type_townhouse`, `type_mobile_home` | — |

**Why tight defaults:** GLA is the denominator of PPSF — stretching it breaks the math. Year-built drives construction era (1975 plumbing/framing ≠ 2020 even fully rehabbed). Recent sales are always better than stale ones. The value floor and interfamily filter kill $0 transfers and family gifts that aren't real comps.

### Target Comp Counts

**Sweet spot: 9 comps = 3 flips + 3 rentals + 3 traditional.**

A flip comp is a double-counter — each one gives you an **ARV** (the resale) AND a **Wholesale** comp (the buy-side). Three flips alone already cover ARV + Wholesale. Rentals give cash-investor As-Is. Traditional (homeowner off-MLS at a discount, no rehab) gives retail As-Is.

- 3 flip comps (= 3 ARV + 3 Wholesale)
- 3 rentals / As-Is investor buys (CORPORATION_BUYER + absentee + still holding)
- 3 traditional non-rehab retail (didn't sell at the top of the market)

**Acceptable fallbacks (each also triggers an early-stop on the waterfall):**
- All comps in the subject neighborhood → 3–5 total is plenty
- 3 flip comps all in the subject neighborhood → stop, even without rentals/traditional

If a bucket is empty after expansion, that's a signal — flag it and do NOT dilute other buckets to compensate.

### Narrow-First Sweep Waterfall

Start as narrow as possible. Walk every time window at the current geography before moving to a wider geography.

| Rung | Geography | Date window | SiftMap payload |
|---|---|---|---|
| 1 | Neighborhood (`neighborhood.name` from subject detail) | 90 days | `neighborhoods: json.dumps([name])`, `neighborhoods_mode: "include"`, `extra_last_sale_date_min` back 90d |
| 2 | Neighborhood | 6 months | same + 183d |
| 3 | Neighborhood | 9 months | same + 274d |
| 4 | Zip | 90 days | drop `neighborhoods`; add `zip_code` + 90d |
| 5 | Zip | 6 months | same + 183d |
| 6 | Zip | 9 months | same + 274d |
| 7 | County | 6 months | drop `zip_code`; use `county_fips` + `county_name` + 183d |

**Why this order:** Walking all three neighborhood time windows before moving to zip means we never accidentally pick up a 6mo zip-wide result that we'd then want to narrow back into neighborhood — we'd already know the neighborhood's dry. Narrower geography wins over fresher date. Same logic for zip before county.

**Target comp counts:**

| Scenario | Stop-walking rule |
|---|---|
| 3 flip comps all in subject neighborhood (any of Rung 1–3) | **Stop.** 3 flips = 3 ARV + 3 Wholesale. That's enough. |
| 3–5 total comps all in subject neighborhood (any of Rung 1–3) | **Stop.** In-neighborhood dominance > zip-wide volume. |
| Zip-wide (Rung 4–6) | Target 9 (3 flips + 3 rentals + 3 traditional). 6 usable minimum. |

**Too many (> ~25 usable) at the current rung → tighten the date window WITHIN the rung (do NOT jump to a wider rung):**
- 90d → 60d → 30d

**Too few → advance one rung at a time.** Stop the moment any early-stop rule above fires.

**GLA / year-built never relax until every geography + date rung has been walked.** They're the PPSF denominator and the construction era. If Rung 7 + loosened GLA/year still under-delivers → flag "thin market". A bad comp is worse than a missing one.

**Zero-comp exit (waterfall exhausted):** If Rung 7 with loosened GLA/year STILL returns zero, do not fabricate values, do not force-widen further, do not run PPSF math on an empty pool. Return:

```json
{
  "comps": [],
  "comp_waterfall_rungs": [
    {"rung": 1, "geography": "neighborhood", "window": "90d",  "returned": 0},
    {"rung": 2, "geography": "neighborhood", "window": "6mo",  "returned": 0},
    ...
    {"rung": 7, "geography": "county",        "window": "6mo",  "returned": 0}
  ],
  "meta": {"thin_market": true}
}
```

The underwriter pipeline catches the empty `comps` array and auto-generates a Manual Review document (`scripts/generate_manual_review_doc.py`) containing the subject dossier, waterfall trail, and recommended human next steps. The standard PDF report is skipped.

### Subdivision / Micro-Pocket Rules
- Do NOT cross major roads (thick yellow lines on Zillow = "do not cross")
- Do NOT cross major waterways (rivers, intracoastal, bays)
- Confirm matching neighborhood/subdivision name when possible

### Property Type Matching
- Ranch ↔ ranch, 2-story ↔ 2-story
- Historic district ↔ same district
- Match front-elevation style (colonial, Tudor, cottage, MCM)
- **Priority when classifying**: SFR > Townhouse > Mobile Home. A MH sale at $X implies a same-GLA SFR clears that number; a TH typically comes in slightly below a same-GLA SFR.

### Days on Market Tracking
- Record the list date and sale date for each comp
- Calculate DOM = sale date minus list date
- The median DOM across the comp set is used for holding cost assumptions in the underwriting report — it is more accurate than a zip-level average
- If any comp sat > 90 days before selling, note it and investigate why (price reduction history, condition issues, title problems)

---

## 3) Market Direction, Sentiment & Active Listings

**Check current market conditions:**
- Actives & Pendings (renovated and unrenovated)
- DOM, price cuts, sale-to-list trajectories

**Active listings ceiling check (required):**
After pulling sold comps, search for properties currently listed that match the comp filters. For each active listing note:
- List price and price per sqft
- How long it has been on the market (days active)
- Condition (renovated vs. as-is)

Flag in the report if any of the following are true:
- An active listing matching the subject has been sitting > 90 days at a price at or below the derived ARV — this is an ARV ceiling risk signal
- Multiple similar active listings are unsold — signals soft demand at the ARV price point
- Active listing inventory significantly exceeds pending/sold volume — a supply overhang

When an active listing ceiling risk is flagged, either adjust the ARV downward or explicitly note the risk in caveats. A long-sitting active listing near ARV is more current market data than a comp from 5 months ago.

**Macro factors to consider:**
- Elections, rate spikes, hurricanes, wildfires
- If remodeled actives languish (90-100+ DOM with price reductions), buyers will price risk in

**Market phase classification:**
| Phase | Indicators |
|-------|------------|
| Hot | Fast pendings, >50% over list, <10 DOM |
| Balanced | Normal DOM, list-price sales |
| Cool | 60+ DOM, price cuts, sitting inventory |

---

## 4) Lot, Zoning & Land Characteristics

**Additional value factors:**
- Expansion potential, ADU eligibility
- Small-lot splits, land assemblies, Opportunity Zones

**Lot size contribution by price tier:**
| Price Tier | Extra 5,000 sf Value |
|------------|---------------------|
| <$500k | $5k-$10k |
| >$500k | $30k-$50k |

**Best-use flag:**
If the lot is unusually large (double lot, clear subdivide potential), the property is in a redevelopment corridor, or the house is functionally obsolete while the lot is desirable, flag for a land value analysis. The standard comp methodology values the improved property. If land value may exceed improved value, note this prominently — a builder or developer may be the right buyer and the standard ARV understates the property's potential.

**Neighborhood patterns to scan:**
- Are additions common?
- Are homes being scraped/rebuilt?
- Common play: "add a primary suite" (+400-500 sf)

---

## 5) Feature & Location Adjustments

Use paired sales when possible; otherwise use these anchor ranges:

### By Price Tier

| Feature | <$500k | >$500k |
|---------|--------|--------|
| Bedroom | +$10k | +$25k |
| Bathroom | +/-$10k | +/-$10k |
| Garage | $10k-$25k | $10k-$25k |
| Carport | $5k-$10k | $5k-$10k |

**Climate adjustment:** Use high end ($25k garage) in very hot/cold markets (AZ, IL)

### Traffic/Commercial/Multifamily Adjacency

| Location Issue | <$500k | >$500k |
|----------------|--------|--------|
| Backing/siding | -$10k | -10-15% |
| Fronting | -$20k | -20% |

### Views/Hillside
- Value can range $100k to $1M in high-end markets
- Compare on same street and similar grade only
- Cross-street often breaks line-of-sight

**Avoid double-counting:** If a comp already reflects a discount, do not deduct again unless normalizing against a non-discounted benchmark.

---

## 6) Basements & ADUs

**Basement rules:**
- Appraisers count above-grade GLA only; basements are NOT GLA
- Basement value: up to ~50% of equivalent above-grade value if finished to same quality
- Less if inferior finish (e.g., drop ceilings)

**ADU/Guest house rules:**
| Scenario | Value Credit |
|----------|--------------|
| Not separately deeded | ~50% of equivalent value |
| Separately deeded/titled | Dollar-for-dollar at local PPSF |

**Always state which rule applied and why.**

---

## 7) Comparable Sales — Three Comp Types

Every sold comp gets exactly one `comp_type` (ARV / AS_IS / WHOLESALE) and one `sub_type`. The classification determines how the comp feeds the final math. Getting this right is what separates an investor-grade comp analysis from a generic one.

The classifier lives in `Shared/clients/tag_classifier.py` (canonical port of the DataSift sales-tagging spec). Call `classify_record_for_comping(detail)` on each candidate — it returns the tagged history and pre-computed ARV / Wholesale candidate lists. See "Single-Sweep + Code Classification" below for the sweep payload.

---

### ARV Comp — Renovated / Retail

Properties that sold in fully updated, retail-ready condition. These anchor the ARV.

**Assign every ARV Comp one of these sub-types:**

| Sub-Type | Description | Implication for ARV |
|----------|-------------|---------------------|
| Post-Flip LLC | Clearly renovated; purchased by an LLC or investor, rehabbed, and resold within ~18 months at a significantly higher price | Strongest ARV comp — this is what a completed investor rehab actually achieved in this market. Also yields a matching Wholesale Comp (their pre-flip buy price) |
| High Owner-Occupant | Sold at a high price but the seller clearly lived there (5+ years, individual not LLC, surface updates only — paint, fixtures, staging — not a full gut renovation) | Treat with caution — owner-occupied homes can achieve prices through time and presentation that a standard investor rehab may not replicate. Apply a 3-5% conservatism if these are the only ARV comps |

**Why the sub-type matters:** A $280k sale by a homeowner who added fresh paint and new fixtures over 5 years is not the same ARV signal as a $280k sale by an LLC that spent $60k on a full kitchen-and-bath renovation. If your ARV is built entirely on owner-occupant comps, note it — the investor's rehab needs to match that finish quality to hit the number.

**Compute:** Median PPSF_ARV

---

### As-Is Comp — Rental / Current Condition

Properties that sold unrenovated or dated-but-functional. These anchor the as-is cash value (what an investor pays for the property today).

**Assign every As-Is Comp one of these sub-types:**

| Sub-Type | Description | Weight for Investor Pricing |
|----------|-------------|----------------------------|
| Rental Cash | Purchased as a rental using all-cash, subject-to, or seller-financed terms | Full weight — this is what a cash investor actually paid for an as-is asset |
| Rental Financed | Purchased as a rental using conventional financing | Reduced weight — financed buyers can justify higher prices than cash investors; this may overstate true cash investor value |
| Low MLS Sale | Sold on-market at below-normal price (estate, distress, condition, quick-close) | Interpret carefully — may reflect unusual motivation more than pure market value |
| Retail As-Is Sale | Wholetail exit — the investor bought distressed, then sold the property on MLS as-is (no renovation) to a retail buyer | Higher than Rental Cash — reflects what retail buyers pay for an on-market as-is listing, not what cash investors pay. Flag separately when reporting median As-Is PPSF |

**How to identify sub-type:**
- Check county records and MLS: was the buyer an LLC or individual? (LLC = likely investor)
- Check Zillow rental history: was the property listed for rent shortly after purchase? (points to Rental)
- Check the SiftMap History tab via `Shared/clients/siftmap_api.py` — shows financing type directly

**How to determine cash vs. financed (NOT visible on Zillow or Redfin):**
- County deed records: mortgage deed or deed of trust recorded alongside the warranty deed → financed; warranty deed alone → cash
- SiftMap `get_detail()` → `sale_history[]` rows include financing flags — this is the fastest lookup
- DataSift CRM History tab: if the comp address is already in the CRM
- If none of these are checked, record financing as "Unknown" — do not assume cash

**If the majority of As-Is Comps are financed:** Flag in the report that the as-is value may be overstated for cash investor buyers. Weight the cash transactions more heavily when computing Median PPSF_AS_IS.

**Compute:** Median PPSF_AS_IS (weight cash transactions more heavily than financed)

---

### Wholesale Comp — Investor Acquisition

The price an investor paid for a distressed property *before* renovation. Every Post-Flip LLC ARV Comp yields a Wholesale Comp — look up what the investor paid when they acquired it. The median of these pre-flip prices gives the Wholesale Anchor.

**Sub-types:**

| Sub-Type | Description | Staleness |
|----------|-------------|-----------|
| Flip Acquisition | Pre-renovation buy price by an LLC that subsequently flipped (paired with a Post-Flip LLC ARV Comp) | Up to 18mo; flag if >12mo |
| Wholesale Original Buy | Wholesaler/investor buy from the homeowner in a ≤3-day wholesale cycle | Always recent (≤6mo) |
| Wholesale Resale | Wholesaler→investor resale in a ≤3-day wholesale cycle (investor-to-investor price) | Always recent (≤6mo) |
| Wholetail Acquisition | Investor buy from homeowner in a ≤90-180-day wholetail cycle | Always recent (≤6mo) |
| BRRR Purchase | Pre-renovation buy price by an LLC that subsequently rehabbed and refinanced (cash-out refi evidence, not a resale) | Up to 18mo; flag if >12mo |

**Where Wholesale Comps come from:**

The SiftMap flip sweep (run at the start of Step 7) is the primary source — it returns both the flip sale AND the pre-flip acquisition in a single `get_detail()` call. `extract_wholesale_anchor()` returns a clean dict with the pre-flip price, date, buyer, and financing type.

Secondary sources for confirmation:
1. Zillow: scroll to "Price History" on the comp's listing page
2. Redfin: check the "Property History" tab
3. County assessor/recorder: deed history

**Record for each Wholesale Comp:**
- `prior_purchase_price` — What the investor paid before the rehab
- `prior_purchase_date` — When they bought it
- `prior_purchase_ppsf` — Prior purchase price ÷ that comp's GLA
- `financing_type` — Cash / Financed / Unknown

**Compute:** Median Wholesale PPSF = median of all `prior_purchase_ppsf` values

Apply to subject: **Wholesale Anchor Value = Median Wholesale PPSF × Subject GLA**

This is more reliable than the ARV × 55% formula fallback because it reflects what investors in this specific market actually paid for distressed assets.

**Fallback hierarchy:**
- 2+ real Wholesale Comps: use median (strongest)
- 1 real Wholesale Comp: use it but note small sample; cross-check with ARV × 55%
- 0 real Wholesale Comps: ARV × 55% formula and flag clearly in the output

---

### Single-Sweep + Code Classification (Python Client)

One SiftMap sweep per waterfall rung. Every returned record is then fed through `Shared/clients/tag_classifier.py` — the canonical port of the DataSift sales-tagging spec — which derives WHOLESALE / WHOLETAIL / FLIP / RENTAL / CORPORATION_BUYER / INSTITUTIONAL_BUYER / INTERFAMILY tags from the raw `sale_history`. Those tags are **not** on the API response; we compute them in code.

**Spec location:** `Shared/sales-tagging-spec.md`
**Implementation:** `Shared/clients/tag_classifier.py`

**Resale windows (from the spec):**

| Tag | Hold between buy and next resale |
|---|---|
| WHOLESALE | 0–3 days |
| WHOLETAIL | 4–60 days |
| FLIP | 61–540 days |
| RENTAL | > 540 days (or corp still holding past 540d) |

Tags land on the BUY-side leg, not the resale. Same-entity linkage (e.g., `TYLER AUSTIN → TYLER ESTATE LLC`) threads LLC-parking legs so the chain reads correctly.

**Sub-type mapping for buckets:**

| Classifier output | Bucket | sub_type |
|---|---|---|
| Buy-side FLIP leg | Wholesale | `Flip Acquisition` |
| Sale-side of a FLIP leg | ARV | `Post-Flip LLC` |
| Buy-side WHOLESALE leg | Wholesale | `Wholesale Original Buy` |
| Sale-side of a WHOLESALE leg | Wholesale | `Wholesale Resale` |
| Buy-side WHOLETAIL leg | Wholesale | `Wholetail Acquisition` |
| Sale-side of a WHOLETAIL leg | As-Is | `Retail As-Is Sale` |
| Arm's-length, no resale tag, owner is NOT investor (high PPSF vs cohort) | ARV | `High Owner-Occupant` |
| Arm's-length, no resale tag, owner is NOT investor (low PPSF vs cohort) | As-Is | `Low MLS Sale` |
| Arm's-length, CORPORATION_BUYER, owner absentee + 3+ props + still holding | As-Is | `Rental Cash`/`Rental Financed` (use `is_cash_sale` flag) |

**Python client call — neighborhood + 90d (Rung 1):**

```python
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "Shared" / "clients"))

from siftmap_api import SiftMapClient
from tag_classifier import classify_record_for_comping

smc = SiftMapClient()

# Step 1 already populated these
subject_detail = smc.get_detail(subject_id)
subject_gla    = subject_detail["living_square_feet"]
subject_year   = subject_detail["years_built"]
subject_use    = subject_detail.get("property_use") or "SFR"
subject_nbhd   = (subject_detail.get("neighborhood") or {}).get("name")

# Locked filters (never relax until every geography + date rung has been walked)
locked = {
    "extra_building_sqft_min":        subject_gla - 350,
    "extra_building_sqft_max":        subject_gla + 350,
    "extra_year_built_min":           subject_year - 15,
    "extra_year_built_max":           subject_year + 15,
    "extra_last_sale_value_min":      1000,
    "extra_is_last_sale_interfamily": False,
    # property_use — default to SFR, add TH/MH only as cross-reference
    "type_single_family": True,
}

# Rung 1 — neighborhood + 90 days
ninety_days_ago = (datetime.utcnow() - timedelta(days=90)).strftime("%Y-%m-%d")
resp = smc.search_zip(
    zip_code=subject_detail["zip"],
    state=subject_detail["state"],
    county_fips=subject_detail["county_fips"],
    county_name=subject_detail["county_name"],
    filters={
        **locked,
        "neighborhoods":            json.dumps([subject_nbhd]),
        "neighborhoods_mode":       "include",
        "extra_last_sale_date_min": ninety_days_ago,
    },
)
# For Rung 2/3: bump extra_last_sale_date_min to 183d / 274d.
# For Rung 4/5/6: drop the neighborhoods keys; keep zip_code.
# For Rung 7: drop zip_code; keep county_fips + county_name.

# Classify every candidate through the tag classifier
arv_comps  = []
as_is_comps = []
wholesale_comps = []
ignored_institutional = []

for row in resp.get("data", []):
    detail = smc.get_detail(row["id"])
    summary = classify_record_for_comping(detail)

    # Quality flag: is this comp in the subject's neighborhood?
    comp_nbhd = (detail.get("neighborhood") or {}).get("name")
    in_neighborhood = bool(subject_nbhd and comp_nbhd == subject_nbhd)

    # Drop any record whose most-recent sale is institutional
    if "INSTITUTIONAL_BUYER" in summary["most_recent_tags"]:
        ignored_institutional.append(detail["address"])
        continue
    if "INTERFAMILY" in summary["most_recent_tags"]:
        continue  # spec: interfamily never a sale comp

    # Wholesale candidates (BUY-side FLIP/WHOLESALE/WHOLETAIL legs)
    for wc in summary["wholesale_ppsf_candidates"]:
        wholesale_comps.append({**wc, "address": detail["address"], "in_neighborhood": in_neighborhood})

    # ARV candidates — sale side of a FLIP leg (the "Post-Flip LLC" resale)
    for ac in summary["arv_ppsf_candidates"]:
        arv_comps.append({**ac, "address": detail["address"], "sub_type": "Post-Flip LLC", "in_neighborhood": in_neighborhood})

    # Most-recent arm's-length sale with no resale tag → retail cohort
    # (the PPSF-band split below tells us ARV-high vs As-Is-low)
    if not summary["has_flip_leg"] and not summary["has_wholetail_leg"] and not summary["has_wholesale_leg"]:
        latest = summary["most_recent"]
        if latest.get("sale_price") and subject_gla:
            retail_ppsf = round(latest["sale_price"] / subject_gla, 2)
            retail_rec = {
                "address": detail["address"],
                "sale_price": latest["sale_price"],
                "sale_date": latest["sale_date"],
                "ppsf": retail_ppsf,
                "is_cash_sale": latest.get("is_cash_sale"),
                "owner_total_properties": (detail.get("owner_info") or {}).get("total_properties"),
                "absenteeOwner": detail.get("absenteeOwner"),
                "in_neighborhood": in_neighborhood,
            }
            # Retail cohort goes into a holding list — classify by PPSF band below
            retail_rec["_cohort"] = "retail_pending_band"
            as_is_comps.append(retail_rec)  # bin later

# Early-stop check — do we already have enough to stop walking the waterfall?
flip_arv_in_nbhd = [c for c in arv_comps if c.get("in_neighborhood") and c.get("sub_type") == "Post-Flip LLC"]
all_in_nbhd = [c for c in (arv_comps + as_is_comps + wholesale_comps) if c.get("in_neighborhood")]

if len(flip_arv_in_nbhd) >= 3:
    # 3 flips in the neighborhood = 3 ARV + 3 Wholesale. Enough.
    stop_walking = True
elif 3 <= len(all_in_nbhd) <= 5 and len(all_in_nbhd) == len(arv_comps + as_is_comps + wholesale_comps):
    # All comps in the neighborhood, and there are 3-5 of them. Enough.
    stop_walking = True
else:
    stop_walking = False
```

**Retail PPSF-band classification (replaces Step 7.5):**

After the classifier pass, the retail cohort (records with no resale tag and an arm's-length homeowner seller) still needs a band split: high PPSF = likely renovated, low PPSF = likely dated.

```python
from statistics import median

retail_pool = [c for c in as_is_comps if c.get("_cohort") == "retail_pending_band"]
cohort_median = median([r["ppsf"] for r in retail_pool]) if retail_pool else 0.0

for r in retail_pool:
    ratio = r["ppsf"] / cohort_median if cohort_median else 0
    if ratio >= 1.15:
        r["sub_type"] = "High Owner-Occupant"  # → ARV bucket
        arv_comps.append(r)
        as_is_comps.remove(r)
    elif ratio <= 0.85:
        r["sub_type"] = "Low MLS Sale"         # stays in As-Is
    else:
        r["sub_type"] = "Unknown — verify photos"  # middle band: Zillow/Redfin photo check
```

**Classification rules (unchanged from the prior version of this doc):**

| PPSF Band | Ratio to Cohort Median | Classification | Action |
|---|---|---|---|
| High | ≥ 115% | ARV Comp — High Owner-Occupant | Use directly; apply 3-5% conservatism if ARV bucket is all homeowner-occupant |
| Middle | 85% – 115% | Unknown | Zillow/Redfin photo check — renovated → ARV; dated → As-Is; unclear → exclude |
| Low | ≤ 85% | As-Is Comp — Low MLS Sale | Use directly |

**Rental / cash-investor As-Is comps:** For records where the classifier threw CORPORATION_BUYER and the buyer is absentee + owns 3+ properties + still holds, treat the acquisition price as a Rental Cash / Rental Financed As-Is comp (use `is_cash_sale`).

**Live-flip signal — MLS reconciliation:**

`classify_record_for_comping` returns `flip_in_progress: true` when a FLIP/WHOLETAIL buy is currently listed Active/Pending. When that fires:

1. The current list price is a real-time ARV probe — stronger than a 5-month-old sale.
2. DOM reconciliation: if the MLS `days_listed` > days since the most-recent sale, the sale is newer truth (the MLS status is stale and hasn't been updated to Sold yet). Use the sale row, not the MLS row.

**Staleness rule for Wholesale Comps:**
- Flip acquisitions older than 12 months: flag and de-weight
- Wholesale and wholetail acquisitions are inherently recent (≤6 months by construction)

---

### Market Premium Calculation (Spread between ARV and As-Is)

This is a market-derived metric — the percentage premium that renovated homes command over unrenovated homes in this micro-market. It reflects buyer willingness to pay for updated finishes. It is NOT an estimate of rehab costs.

```
Market Premium (%) = (PPSF_ARV - PPSF_AS_IS) / PPSF_AS_IS × 100%
```

Sanity check:
- Typical spread in stable markets: 10-30%
- Florida wholesale markets with heavy distressed-vs-retail separation: 80-150% is normal
- Less than 5%: Comps are probably miscategorized — re-examine

Flag the spread in the output regardless of whether it's in the typical range.

---

## 8) Time & Size Normalization

### Time Adjustment
- Adjust any comp older than 3-6 months
- Use local trend (monthly appreciation/depreciation from MLS medians or repeat sales)
- Example: +/-3-6% annualized

**Market cycle awareness:**
- Account for 2022 peak / 2023-2024 trough + rebound patterns
- Do not justify today's value with an unadjusted 2022 peak comp

### Size Curve
- Smaller homes tend toward higher PPSF
- Larger homes tend toward lower PPSF
- Normalize when comp is near min/max of neighborhood size range

---

## 9) Final ARV Assembly

### Calculation Steps

1. Base PPSF = Median PPSF_AS_IS (unrenovated baseline)
2. Apply Market Premium (spread) to get Renovated PPSF (should match Median PPSF_ARV; use the ARV median directly when sample is strong)
3. Apply market sentiment (0-7% tweak):
   - 0-2%: Cooler market
   - 3-5%: Balanced
   - 5-7%: Very hot (50%+ over list, fast pendings)
4. Fold in adjustments from Steps 5-6 not already captured in comp averages
5. Calculate ARV = Adjusted PPSF × Subject GLA (above-grade only)
6. Present confidence band (±2-5%) tied to comp spread and market volatility
7. Compute Wholesale Anchor = Median Wholesale PPSF × Subject GLA (or ARV × 55% if no real comp data)
8. Compute As-Is Value = Median PPSF_AS_IS × Subject GLA (pure comp-derived) — this is distinct from "ARV minus rehab" which is what the underwriting report computes separately
9. Report median DOM from the comp set (for holding cost assumptions in underwriting)

---

## Output Template

### A) Step-by-Step ARV Breakdown

```
As-Is PPSF (median):                    $___
  Cash comps:                           ___ of ___ total  (flag if majority financed)
ARV PPSF (median):                      $___
  Post-Flip LLC comps:                  ___ of ___ total
Market Premium (ARV vs As-Is spread):   ___%
Sentiment Adjustment:                   ___%
Feature Adjustments:                    $___
Time/Size Adjustments:                  $___
Final ARV:                              $___
Confidence Range:                       $___-$___

Wholesale Anchor PPSF:                  $___  (real comps OR formula: ARV × 55%)
Wholesale Anchor Value (subject GLA):   $___
As-Is Value (subject GLA × As-Is PPSF): $___
Median DOM (from comp set):             ___ days
```

### B) Comps Summary Table

| Address | Sale Date | Sale Price | GLA | Bed/Bath | Year | Comp Type | Sub-Type | PPSF | DOM | Financing | Prior Buy Price | Wholesale PPSF | Adjustments | Adj. Value |
|---------|-----------|------------|-----|----------|------|-----------|----------|------|-----|-----------|-----------------|----------------|-------------|------------|

Column notes:
- Comp Type: ARV / AS_IS / WHOLESALE
- Sub-Type: Post-Flip LLC / High Owner-Occupant / Rental Cash / Rental Financed / Low MLS Sale / Flip Acquisition / BRRR Purchase
- DOM: List date to sale date in days
- Financing: Cash / Financed / Unknown
- Prior Buy Price: Pre-renovation purchase price (for Post-Flip LLC ARV comps only — these are the source of paired Wholesale Comps)
- Wholesale PPSF: Prior Buy Price ÷ comp GLA

### C) Market Overview
- Median sale price, median PPSF, median DOM from the comp set
- Sale-to-list ratio, percentage sold over list
- Active vs. pending counts
- Market phase: Hot / Balanced / Cool
- Active listings alert: List any active listings sitting > 90 days at or below ARV (ARV ceiling risk)

### D) Sources & Assumptions
- Data sources used (Zillow, Redfin, county, MLS, SiftMap)
- Time window and radius applied
- Subdivision/micro-pocket constraints
- Outlier exclusions and reason
- As-Is Comp breakdown: ___ cash / ___ financed / ___ unknown
- Wholesale Anchor source: Real comp data (___ comps from SiftMap flip sweep) or Formula fallback (ARV × 55%)

### E) Recommendations & Caveats
- Steps needed to verify data
- Confirm no double-counting of adjustments
- Re-check if comps span a volatile period
- Flag if ARV comps are all High Owner-Occupant (ARV achievability caveat for investor rehab)
- Flag if As-Is Comps are majority financed (cash-investor as-is value may be overstated)
- Flag if Wholesale Anchor is formula-derived only (no SiftMap flip sweep matches)
- Flag if active listing overhang exists near ARV price point
- Flag if best-use/land value analysis is warranted (unusually large lot, teardown scenario)
- Disclaimer: This analysis mimics an appraisal process but is not a licensed formal appraisal.
