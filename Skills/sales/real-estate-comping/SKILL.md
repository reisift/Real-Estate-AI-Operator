---
name: real-estate-comping
description: >
  Investor-grade property valuation and comparable sales analysis. Use when the user needs to
  comp a property, determine ARV, analyze comparable sales, or perform property valuation.
  Produces ARV, market (homeowner/retail), as-is, and wholesale anchors via SiftMap +
  tag_classifier. Zillow is an optional unlock later (see references/zillow-unlock.md) —
  dedupe into market sales + rare assessor-lag investor buys, not a second comps engine.
  Does NOT estimate rehab. Owner: Roma. Standalone posts to the Sift record; underwrite
  playbook suppresses that.
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# rules in reference/models.md
# A/B result 2026-12-15: 99% cheaper on the skill step than anthropic:claude-sonnet-4-6 (51% whole run).
# Savings table: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember
  fallback: anthropic:claude-sonnet-4-6
---

# Real Estate Comping Skill

**Owner:** Roma. **When:** comps / ARV / as-is / wholesale buy price on an address. **Not:** rehab alone (`rehab-estimator`), buyers alone (`siftmap-buyer-finder`), or a full offer package (`playbooks/underwrite.md`). A standalone run posts the comps block on the Sift message board and under the Discord reply. Roma's reply is one sentence. The underwrite playbook sets `post_note=False`.

**Brain (why):** `brain/datasift/methodology-comps.md` and `brain/datasift/acquisitions.md` — filters, discipline, who makes the offer. This SKILL.md is the **how** (waterfall, buckets, tool).

Produce an investor-grade property valuation. Every disclosure-state run delivers:

- **ARV** — Flip resales (renovated exit).
- **Market** — Homeowner / listed general sales average.
- **As-Is** — Rental / investor buys in current-condition shape.
- **Wholesale** — What flippers paid to acquire (before rehab/resale).

Primary data path is **SiftMap**. Zillow/Redfin are optional unlocks — see `references/zillow-unlock.md`. This skill does not estimate rehab — that's `rehab-estimator`.

### Optional: Zillow unlock (not wired)

After the SiftMap waterfall: recent Zillow solds → match owner history in SiftMap → skip if already a comp. New non-investor sales top up **market**. Investor buys Zillow shows before assessor updates are rare lag fills (SiftMap pending-investor usually already has them). Does not replace flip ARV/wholesale math.

---

## Three Comp Types (Disclosure States)

Every sold comp gets one of three types. Getting this right is what separates an investor-grade analysis from a generic one.

### ARV Comp — Renovated / Retail

A property that sold in fully updated, retail-ready condition. Anchors the ARV side of the math.

Sub-classifications (affects ARV confidence, not math):
- **Post-Flip LLC** — Clearly renovated; bought by an LLC, rehabbed, resold within ~18 months at a materially higher price. Strongest ARV comp — this is what a completed investor rehab actually achieved in this market. Also feeds the Wholesale Anchor (their buy-side price becomes a Wholesale Comp).
- **High Owner-Occupant** — Sold at a high price but the seller clearly lived there (5+ years, individual not LLC, surface updates only — paint/fixtures/staging — not a full gut). Treat with caution; owner-occupants can sometimes achieve prices through time and presentation that a standard investor rehab can't. Apply a 3-5% conservatism if these are the only ARV comps available.

### As-Is Comp — Rental / Current Condition

A property that sold unrenovated or dated-but-functional. Anchors the as-is cash value.

Sub-classifications:
- **Rental Cash** — Bought as a rental with cash, sub-to, or seller financing. Full weight — this is what a cash investor actually paid for an as-is asset.
- **Rental Financed** — Bought as a rental with conventional financing. Reduced weight — financed buyers justify higher prices than cash investors. If the As-Is bucket is majority financed, flag that as-is value may be overstated.
- **Low MLS Sale** — Sold on-market at a below-normal price (estate, distress, condition, quick close). Interpret carefully; may reflect unusual motivation more than market value.

### Wholesale Comp — Investor Acquisition

The price an investor paid for a distressed property *before* renovating and reselling. Every Post-Flip LLC ARV comp yields a Wholesale Comp by looking up what that investor paid to acquire it. Median Wholesale PPSF × subject GLA = Wholesale Anchor.

When real Wholesale Comps are unavailable, fall back to ARV × 55% and flag clearly in the output.

---

## Workflow Overview

1. **Pull the subject dossier FIRST** → `SiftMapClient.get_detail(subject_id)`. Required fields: `living_square_feet`, `years_built`, `bedrooms`, `bathrooms`, `neighborhood.name`, `subdivision`, `property_use` (SFR/TH/MH), `owner_info.total_properties`, `absenteeOwner`. Without these you don't know the filter set — do not sweep first.
2. **Identify state** → disclosure or non-disclosure
3. **Route to framework** → `references/disclosure-prompt.md` or `references/non-disclosure-prompt.md`
4. **Run the narrow-first sweep waterfall** (Rung 1 → 7: nbhd 90d → nbhd 6mo → nbhd 9mo → zip 90d → zip 6mo → zip 9mo → county 6mo). One SiftMap sweep per rung. Stop early on any of: 3 flip comps in the subject neighborhood, 3–5 total all-in-neighborhood, or 9 zip-wide.
5. **Classify every sale via `clients/tag_classifier.py`** — single call to `classify_record_for_comping(detail)` per candidate. No more `extra_investor_transaction_type` API filter; the classifier derives WHOLESALE/WHOLETAIL/FLIP/RENTAL/INSTITUTIONAL/CORPORATION/INTERFAMILY from `sale_history` + `mls_history`.
6. **Bucket the tagged cohort** → ARV / As-Is / Wholesale per the sub-type table below.
7. **Check comp counts per bucket** → if under 9 usable, expand one rung of the waterfall. If over ~25, tighten the date window.
8. **Run the 9-step analysis** → classify comps, adjust, normalize
9. **Generate deliverables** → in-context analysis + Excel workbook

### Narrow-First Sweep Waterfall

**First:** size the subject neighborhood and zip (same asset class, no sale-date filter). Inventory decides whether narrow rungs are worth walking.

| Inventory signal | Behavior |
|---|---|
| Neighborhood &lt; ~200 same-class homes | Skip most nbhd date rungs (one 6mo probe) → zip sooner; then search **neighboring neighborhoods** seen inside 3 mi |
| Zip &lt; ~3000 same-class homes | Shorten zip walk → county sooner; pull **adjacent zips** discovered inside 3 mi |
| Otherwise | Full narrow-first walk |

Always start as narrow as the inventory allows. Walk time windows at each geography before widening — **unless** inventory says that geography is too small to expect comps.

| Rung | Geography | Date | Filter payload (SiftMap keys) |
|---|---|---|---|
| 1 | **Neighborhood** (`neighborhood.name` from subject detail) | 90 days | `neighborhoods: json.dumps([name])`, `neighborhoods_mode: "include"`, `extra_last_sale_date_min` back 90d |
| 2 | **Neighborhood** | 6 months | same + 183d |
| 3 | **Neighborhood** | 9 months | same + 274d |
| 4 | **Zip** | 90 days | drop `neighborhoods`; add `zip_code` + 90d |
| 5 | **Zip** | 6 months | same + 183d |
| 6 | **Zip** | 9 months | same + 274d |
| 7 | **County** | 6 months | drop `zip_code`; use county address + 183d |
| + | Neighbor nbhds / adjacent zips | 6 months | when inventory small or set still thin |

**Radius ladder (after candidates are open):** use the smallest of 1.0 → 1.5 → 2.0 → **3.0** mi that yields ≥3 usable comps. Prefer closer sales; 3 mi is the hard cap.

**Why this order:** Walking neighborhood time windows before zip means we never pick up a 6mo zip-wide result we'd rather have kept local — unless inventory already told us the neighborhood can't support comps. Narrower geography wins over fresher date when the pocket is large enough.

GLA ±350, year-built ±10 (relax to ±15 last), `extra_is_last_sale_interfamily: false`, and the subject property-type filter stay locked at every rung. Date, geography, and radius are what relax. If the full walk still under-delivers, flag "thin market" — a bad comp is worse than a missing one.

### Target Comp Counts — what "enough" actually means

**Sweet spot: 9 comps = 3 flips + 3 rentals + 3 traditional.**

Flip comps are double-counters — each one gives you an **ARV** (the resale) AND a **Wholesale** comp (the buy-side). So 3 flips alone already covers ARV + Wholesale. Rentals cover cash-investor As-Is. Traditional (off-MLS-at-a-discount, non-rehab) covers retail As-Is.

| Scenario | Minimum acceptable |
|---|---|
| All comps within subject neighborhood | 3–5 total — stop walking the waterfall |
| Zip-wide | 9 total (target), 6 usable minimum |
| Bucket target per comp type | 3 flips, 3 rentals, 3 traditional retail |

If you hit 3 flips in the same neighborhood at Rung 1, you're done — that's ARV + Wholesale covered, just fill rentals and traditional from the same sweep.

## State Detection & Routing

- **Non-Disclosure States** (sold prices not publicly recorded): TX, UT, WY, NM, ID, MT, ND, AK, KS, MS, LA, MO
- **Disclosure States**: All other US states

**Routing:**
- Non-disclosure state → Read `references/non-disclosure-prompt.md`
- Disclosure state → Read `references/disclosure-prompt.md`

## Quick Reference

| Framework | States | Key Method | Price Source |
|-----------|--------|------------|--------------|
| Disclosure | Most US states | As-Is PPSF + ARV PPSF + Wholesale Anchor PPSF | MLS sold (Zillow/Redfin) + SiftMap flip acquisitions |
| Non-Disclosure | TX, UT, WY, NM, ID, MT, ND, AK, KS, MS, LA, MO | Triangulation (LLP + DOM, Deed of Trust, Tax Ratio) | Derived estimates |

---

## Single-Sweep + Code Classification (Disclosure States)

Every comping run runs **one** SiftMap sweep per waterfall rung. We do NOT filter the API by `extra_investor_transaction_type` — that filter is unreliable and splits a single cohort into three API calls.

Instead, each returned record goes through `clients/tag_classifier.py → classify_record_for_comping(detail)`, which replicates the DataSift sales-tagging spec in code. The classifier returns:

- `tagged_history` — every sale leg tagged per the spec (WHOLESALE / WHOLETAIL / FLIP / RENTAL / INSTITUTIONAL_BUYER / CORPORATION_BUYER / INTERFAMILY / MLS)
- `arv_ppsf_candidates` — post-flip resale prices (strongest ARV signal)
- `wholesale_ppsf_candidates` — FLIP / WHOLESALE / WHOLETAIL **buy-side** prices (feed the Wholesale Anchor)
- `flip_in_progress` — true when a FLIP/WHOLETAIL buy is currently listed Active/Pending on MLS (a live flip's list price is a real-time ARV probe)
- `mls_listed_now` — any Active/Pending MLS event right now

### Canonical references

- **Spec:** `reference/sales-tagging-spec.md` — the definitions (windows, keyword lists, is_investor_sale composite)
- **Implementation:** `clients/tag_classifier.py` — the Python classifier
- **API client:** `clients/datasift_account.py (map-search / map-detail)` — SiftMap calls (do NOT use browser automation)

### Resale windows (from the spec)

| Tag | Hold days between buy and resale |
|---|---|
| WHOLESALE | 0–3 days |
| WHOLETAIL | 4–60 days |
| FLIP | 61–540 days |
| RENTAL | > 540 days, or a corporation still holding past 540 days |

Tags land on the **buy-side** transaction (the investor's acquisition), not the resale. Resale legs are blank because they're classified via the prior leg.

### Additional investor-activity heuristics (from subject + comp dossier)

The API exposes these signals directly on the detail record — use them alongside the tag classifier to decide whether the CURRENT owner is an investor (not just whether a past sale was investor-driven):

- `owner_info.total_properties` — **owners with 3+ properties** are treated as investors (not 2; most single-rental landlords or mis-tagged trust owners fall in the 2-property bucket)
- `absenteeOwner` — true = owner's mailing address differs from the site; combined with total_properties ≥ 3 this is the fastest "is the seller an investor" test
- `investor_off_market_score` / `investor_on_market_score` — SiftMap's internal AI score; useful as a tiebreaker but never as a primary classifier

---

## Core Comping Rules (Both Frameworks)

### Default Filter Block — Apply to EVERY Sweep

Every comp sweep — investor transaction sweep, retail comp sweep, MLS pull — starts with this filter set. Tight defaults are how we keep comp quality high. Open up only if we can't hit the minimum bucket counts (see Adaptive Ladder below).

| Filter | Default | Never relax |
|---|---|---|
| GLA | subject_gla ± 350 sqft | — |
| Year built | subject_year ± 10 years (relax to ±15 only after full waterfall) | — |
| New construction | exclude year_built ≥ current_year − 2 | ✓ always on |
| Sold date | last 90d then 6mo then 9mo | — |
| Distance | prefer ≤ 1.0 mi, then 1.5 → 2 → 3 mi ladder (lat/lon / parcel centroid) | hard cap 3 mi |
| Inventory | size nbhd + zip (same asset class) before sweeping; small nbhd (<200) / small zip (<3000) expand to neighbors earlier | — |
| Min sale value | $1,000 | ✓ always on |
| Interfamily transfer | excluded (`extra_is_last_sale_interfamily: false`) | ✓ always on |
| Property type | match subject primary; include TH + MH as cross-reference | — |

SiftMap keys: `extra_building_sqft_min/max`, `extra_year_built_min/max`, `extra_last_sale_date_min`, `extra_last_sale_value_min`, `extra_is_last_sale_interfamily`. See `reference/datasift-api.md` §1a for the full reference.

### Target Comp Counts — 9 ideal (or 3–5 all-in-neighborhood)

One sweep, three buckets. Per bucket:
- **3 flip comps** — each one counts twice: the resale = **ARV comp**, the buy-side = **Wholesale comp**. Three flips alone = ARV + Wholesale covered.
- **3 rentals / As-Is investor buys** — cash-investor As-Is signal (CORPORATION_BUYER + absentee owner + still holding)
- **3 traditional off-MLS non-rehab** — homeowner resales that didn't sell at the top of the market (retail As-Is cohort — low-PPSF retail and wholetail exits)

If a bucket comes back empty, that's a signal — not an excuse to dilute the others. Flag it in the output.

**Early-stop rule:** If all 3 flip comps are inside the subject neighborhood after Rung 1, stop walking the waterfall even without a full 9 — a neighborhood-scoped flip triplet is stronger than a zip-wide 9-comp set.

### Adaptive Ladder — Narrow-first, then expand one rung at a time

Start at **Rung 1** (neighborhood + 90 days). Walk out only when the current rung under-delivers.

**If the current rung returns > ~25 usable comps → tighten the date window WITHIN the rung (do NOT jump out to a wider rung):**
- 90d → 60d → 30d

**If the current rung is under target → advance one rung:**
1. Neighborhood + 90d
2. Neighborhood + 6mo
3. Neighborhood + 9mo
4. Zip + 90d
5. Zip + 6mo
6. Zip + 9mo
7. County + 6mo

**Stop walking the moment you hit any of these:**
- 3 flip comps in the subject neighborhood (ARV + Wholesale covered — that alone is enough)
- 3–5 total comps all in the subject neighborhood
- 9 total comps zip-wide (3 flips + 3 rentals + 3 traditional)

**Only if Rung 7 is still thin → relax year-built, then GLA, as a last resort:**
- Year ±10 → ±15
- GLA ±350 → ±500 (hard cap at ~30% of subject GLA)

GLA and year-built are the denominator (PPSF math) and the construction era. They never tighten inward and never relax until every geographic + date option has been walked. If you're at Rung 7 + loosened GLA/year and still can't hit the minimums → flag "thin market" in the output. A bad comp is worse than a missing one. **Do not invent comps or stretch into a different asset class (no condo-for-SFR).** Thin market = caution / manual research / maybe skip the opportunity — do not be the one creating the comps unless the operator accepts that risk.

**Land:** out of scope for this skill (APN / SiftMap land comps is a separate skill later).

**Zero-comp exit:** If Rung 7 (plus the last-resort GLA/year loosening) STILL returns zero comps, do not fabricate a value. Return an empty comp set plus the waterfall-rungs record (each rung's geography, window, and count). The underwriter pipeline catches this and auto-generates a Manual Review document via `scripts/generate_manual_review_doc.py` — subject dossier, rungs tried, recommended human next steps. Auto-valuation from a zero-comp baseline is never produced.

### Other Comp Discipline
- **Subdivision**: Same micro-pocket; do not cross major roads or waterways
- **Property type**: Match elevation style (ranch↔ranch, 2-story↔2-story)
- **Property-type priority**: SFR > Townhouse > Mobile Home. A MH at $X implies a same-GLA SFR clears that number; a TH typically comes in slightly below a same-GLA SFR.

### Feature Adjustments (by price tier)

See `references/adjustment-cheatsheet.md` for full table.

| Feature | <$500k Tier | >$500k Tier |
|---------|-------------|-------------|
| Bedroom | +$10k | +$25k |
| Bathroom | ±$10k | ±$10k |
| Garage | $10-25k | $10-25k |
| Traffic (backing) | -$10k | -10-15% |
| Traffic (fronting) | -$20k | -20% |

### Basement / ADU
- Basements: Not counted as GLA; value at ~50% of above-grade PPSF if finished
- ADUs: 50% value if not separately deeded; 100% if separately titled

---

## Required Deliverables

Every comping run produces two outputs:

### 1. Excel Workbook (`generate_excel_report.py`)
Multi-sheet workbook with:
- **Executive Summary** — key findings at a glance
- **Subject Property** — full property details
- **Comparable Sales** — comps table with ARV / As-Is / Wholesale classification
- **Adjustments Detail** — line-by-line adjustment breakdown
- **Market Analysis** — market metrics and trends
- **ARV Calculation** — step-by-step ARV math
- **Sources & Notes** — data sources, parameters, recommendations

### 2. In-Context Analysis
Detailed tables shown in the conversation:
- Step-by-step ARV breakdown
- Comps summary table (address, sale date, price, GLA, beds/baths, year, classification, adjustments, final adjusted value)
- Market overview (median price, PPSF, DOM, sale-to-list ratio, market phase)
- Sources & assumptions
- Recommendations & caveats

---

## Output JSON Structure (for Excel generator)

```json
{
    "subject_property": {
        "address": "606 W Yukon St", "city": "Tampa", "state": "FL", "zip": "33604",
        "county": "Hillsborough", "subdivision": "Oakdale",
        "property_type": "Single Family",
        "gla": 1420, "lot_size": 5600, "beds": 3, "baths": 2, "year_built": 1962,
        "condition": "Dated"
    },
    "comps": [
        {
            "address": "...", "sale_date": "2026-02-15", "list_date": "2026-01-10",
            "days_on_market": 36, "sale_price": 285000, "gla": 1380, "ppsf": 206.52,
            "beds": 3, "baths": 2, "year_built": 1960,
            "comp_type": "ARV",              // ARV | AS_IS | WHOLESALE
            "sub_type": "Post-Flip LLC",     // see full list below
            "financing_type": "Cash",        // Cash | Financed | Unknown
            "is_flip": true,
            "prior_purchase_price": 125000,
            "prior_purchase_date": "2025-08-01",
            "prior_purchase_ppsf": 90.58,
            "condition": "Renovated",
            "distance": 0.3,
            "total_adjustments": -5000,
            "adjusted_value": 280000
        }
    ],
    "comp_analysis": {
        "as_is": {
            "count": 4, "median_ppsf": 105.00, "avg_ppsf": 108.20,
            "cash_count": 2, "financed_count": 2, "financing_flag": false
        },
        "arv": {
            "count": 5, "median_ppsf": 215.00, "avg_ppsf": 218.40,
            "post_flip_count": 3, "owner_occupant_count": 2
        },
        "wholesale": {
            "median_ppsf": 90.00, "comp_count": 3,
            "source": "real_comps",          // real_comps | formula_fallback
            "anchor_value": 127800           // median_ppsf * subject_gla
        },
        "market_premium_pct": 104.8          // (arv_ppsf - as_is_ppsf) / as_is_ppsf * 100
    },
    "market_overview": { },
    "arv_calculation": { },
    "adjustments_applied": [ ],
    "sources": ["MLS", "SiftMap", "County Records", "Zillow"],
    "search_parameters": { "time_window": "90 days", "radius": "0.5 mi", "gla_range": "1300-1600 sqft" },
    "recommendations": [ ],
    "caveats": [ ]
}
```

**Valid `sub_type` values** (`comp_type` in parens):
- `Post-Flip LLC` (ARV) — retail sale by flipper, fully renovated
- `High Owner-Occupant` (ARV) — high-priced long-term-owner sale; apply conservatism
- `Rental Cash` (AS_IS) — investor rental buy, cash
- `Rental Financed` (AS_IS) — investor rental buy, financed (de-weight)
- `Low MLS Sale` (AS_IS) — below-market on-MLS sale
- `Retail As-Is Sale` (AS_IS) — wholetail exit to retail buyer, no renovation
- `Flip Acquisition` (WHOLESALE) — pre-flip buy (up to 18mo old, flag if >12mo)
- `Wholesale Original Buy` (WHOLESALE) — wholesaler buy from homeowner, ≤3-day cycle
- `Wholesale Resale` (WHOLESALE) — wholesaler→investor resale, ≤3-day cycle
- `Wholetail Acquisition` (WHOLESALE) — investor buy preceding a wholetail exit
- `BRRR Purchase` (WHOLESALE) — pre-rehab buy paired with cash-out refi

### Generate

```bash
python scripts/generate_excel_report.py output_report.xlsx data.json
```

---

## Execution Instructions

1. Gather property address
2. **Pull the subject dossier** via `SiftMapClient.get_detail(subject_id)` — GLA, year, bed/bath, `neighborhood.name`, `subdivision`, `property_use`, `owner_info.total_properties`, `absenteeOwner`. Every filter downstream keys off this.
3. Determine state and disclosure status from the dossier
4. Load the appropriate framework (`disclosure-prompt.md` or `non-disclosure-prompt.md`)
5. Add property context if provided (condition, seller notes, known issues)
6. **Walk the narrow-first waterfall** (Rung 1 → 7: neighborhood 90d/6mo/9mo, then zip 90d/6mo/9mo, then county 6mo). One SiftMap sweep per rung. Stop early on 3 in-neighborhood flips, 3–5 all-in-neighborhood total, or 9 zip-wide.
7. **Classify every candidate** by calling `classify_record_for_comping(detail)` from `clients/tag_classifier.py`. Bucket into ARV / As-Is / Wholesale per the sub-type table.
8. Cross-check ARV / As-Is candidates against Zillow/Redfin photos (condition) and MLS (DOM, list date). Reconcile MLS staleness: if a comp's MLS `days_listed` > days since its most-recent sale, the sale is newer truth — not the MLS status.
9. Execute the 9-step analysis from the prompt framework
10. Verify results against market knowledge
11. Compile JSON per the structure above
12. Run `generate_excel_report.py` for Excel output
13. Deliver both outputs (Excel + in-context analysis)

---

## Special Considerations

### Non-Disclosure State Caveats
- Wider confidence bands (±5-7% vs ±2-5%)
- Must derive sold prices using triangulation
- Recommend "Option Period Verification" once under contract
- SiftMap flip sweep still works — mortgage records are public in non-disclosure states and the SiftMap History tab surfaces them

### Market Sentiment Adjustments
- Hot market (fast pendings, >50% over list): +5-7%
- Balanced market: +3-5%
- Cool market (60+ DOM, price cuts): 0-2% or negative

### ARV vs As-Is Spread Sanity Check
Market Premium = (ARV PPSF − As-Is PPSF) / As-Is PPSF × 100

- Typical spread: 10-30% in stable markets; can exceed 50-150% in markets with heavy distressed vs. retail separation (Florida wholesale markets commonly run 80-150%)
- Less than 5%: Comps are probably miscategorized — re-examine
- Flag the spread in the output regardless

### Wholesale Anchor Reliability Check
- 2+ real Wholesale Comps available: use median as Wholesale PPSF (strongest input)
- 1 real Wholesale Comp: use it but note the small sample; cross-check with ARV × 55%
- 0 real Wholesale Comps: fall back to ARV × 55% and flag clearly

### Active Listings Ceiling Check
After pulling sold comps, scan current active listings. A listing sitting 90+ days at or below ARV is a more current market signal than a 5-month-old sale. Flag it and consider whether ARV needs adjustment downward.

### DataSift / CRM Check
If the subject or a comp already has a record in DataSift, use `clients/datasift_account.py` to pull it. The CRM History tab is the authoritative source for financing type (cash vs. financed) on any transaction already in the system.
