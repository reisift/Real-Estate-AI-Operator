---
type: concept
created: 2026-12-15
updated: 2026-12-15
tags: [comps, arv, underwriting, siftmap]
see_when:
  - comps
  - comping
  - arv
  - wholesale anchor
  - comparable sales
  - as-is value
  - flip comps
---
# Comping methodology (operator)

See also [[datasift/acquisitions]], [[datasift/methodology-rehab]], [[datasift/methodology-offer-math]], [[datasift/features/siftmap/how-to-pull-comps-using-siftmap-in-datasift]].

Value for an offer comes from **what sold recently nearby**, not from tax assessed value alone. Exit buyers’ lenders will look at similar sales — so we mirror that discipline when we set ARV and the buy.

General principles below are the team’s underwriting discipline (geography, classification, exclusions). They are **not** market-specific branding.

## Live skill
**Roma** runs **`real-estate-comping`** (`real_estate_comping`). That skill’s SKILL.md is the **how** (waterfall code, buckets, board note). This page is the **why**.

- Clear “comps / ARV on {address}” → run it.
- A standalone comps run posts the comps block on the record message board and in chat. `post_note=false` is only for the underwrite playbook, which writes its own note.
- Unclear → ask; don’t invent; don’t go silent. When done, ask if they need anything else, then wait.

## Subject first
Pull square footage, property type, year built, and neighborhood **before** any sweep — so comps can run alone. Prefer **SiftMap** for subject facts and sales (nationwide). The Records page is often blank for properties not yet in the account.

## Waterfall (time, then geography)
1. Neighborhood — **90 days**, then 6 months, then 9 months.
2. Adjacent neighborhoods / the **zip** — only when the neighborhood set is still thin. Same time steps.
3. Then the **county** if still thin. A full neighborhood set does not widen.
4. Never jump past a nearer rung while recent sales exist. Never lean on old years when recent comps exist.
5. Comp by **neighborhood**, not by subdivision (subdivision sits inside the neighborhood).
6. **Enough is enough:** 3–5 solid neighborhood comps. Ideal set ≈ **3 flips + 3 wholesale/acquisition + 3 traditional/rental = ~9**.

**Too many candidates:** tighten to ~last 3 months, **±350 sq ft**, **±10–15 years** of build. Same asset class only (SFR with SFR; townhouse / mobile only when the subject is that). A dirt-cheap sale followed by a huge resale is often **new construction**, not a flip — exclude brand-new builds from the ARV set.

## Radius and barriers
Prefer closer sales. Inside the same quarter-mile, a newer sale ranks above an older one. A deed more than double that house's own estimated value is not a comp. Radius ladder **1 → 1.5 → 2 → 3 miles** (hard cap 3). Price the closest recent sales. A comp whose estimated value is well above or below the subject is a different pocket, even when the neighborhood name matches. A flip resale needs a real buy, not a $100 deed or an iBuyer purchase. Do not invent a market across a major highway, large water, or train tracks when you can avoid it. **Inventory first:** size the neighborhood/zip (same asset class) before expecting volume — a tiny pocket rarely has three good sales in six months.

## Three values (never confuse them)
| Value | What it is | Typical signal |
|-------|------------|----------------|
| **ARV** | Rehabbed / retail-ready exit | Flip **resale** (post-rehab) |
| **As-is** | Livable / rental / current condition | Rental buys, dated sales, wholetail-ish exits |
| **Wholesale** | What an investor **paid to acquire** before rehab | Flipper’s **buy** price; wholesale / wholetail acquisitions |

Reports say **As-Is** and **ARV** — not “Bucket A/B.” Comps return ARV, as-is, and wholesale.

## Reading a flip
On a completed flip: **purchase = wholesale comp**, **resale = ARV**, and the condition at resale shows how much rehab got there. Three flips → three wholesale comps and three ARV comps. The purchase is the prior sale on History, found by transaction type, not estimated value and not Sold Properties `sale_amount` on the resale. A flip sold in the **last ~6 to 9 months** is the strongest ARV signal. Nine months is a SiftMap window. Bought and not yet resold (or only pending) is **not** a completed flip yet — the current owner may still be the investor mid-deal.

## Transaction windows (classification)
Approximate hold windows used when tagging sale history (the live skill’s classifier):
- **Wholesale** — buy → resell in roughly **~0–3 days**
- **Wholetail** — short hold / light lift (weeks to a few months)
- **Flip** — buy → rehab → sell within about **~18 months**

Cash alone does **not** make someone an investor (vacation / primary possible). A non-LLC buyer can still count if **absentee** and owning **3+** properties. Trusts sometimes. Prefer classifying from **sale history**, not a raw $/sqft shortcut.

## Investor vs exclude
- **Investor signal:** absentee + 3+ properties, flip/wholesale/wholetail chains, pending investor purchases by multi-property owners.
- **Exclude:** intra-family / non-arm’s-length, institutional / iBuyer-style buys, **$0** deed transfers (trust/estate conveyance — not a market sale). The heir you talk to can still be the seller even if someone else is owner of record.
- **Chains:** wholesaler → investor → flip happens. Investor-to-investor as-is chains can mean a **wholetail** path (close and list lightly improved) instead of a pure wholesale.

## Size / thin-market guards
Compare the subject to the **comp set**, not the whole zip (zips mix unlike communities). If the subject is far larger/odder than its comps (e.g. two buildings on one parcel), **don’t force a value** — flag manual underwriting and show that the guard ran. No usable comps after the full waterfall → thin market / manual path with the data on hand and the reason. Being the one who “creates” comps in a dead pocket is high risk unless the operator chooses that.

## MLS lag
SiftMap MLS status can lag: “pending” may already be sold. Recent purchase + current listing/pending often means a flip in progress. Long DOM with a sale last week often means it closed.

## Outside sources
Prefer DataSift / SiftMap over scraping listing sites. Optional Zillow/Redfin unlocks are **dedupe fill** for market sales — not a second comps engine (see below). County assessor notes per market beat a random URL list.

## Zillow (optional unlock later)
After SiftMap: recent Zillow solds → match owner history → **dedupe**. New non-investor sales can top up **market**. Investor buys Zillow shows early are rare lag fills. Flip ARV + wholesale stay on SiftMap. See skill `references/zillow-unlock.md`.

**Land** comps are a separate skill. This page covers residential: SFR, townhouse, mobile, etc.

## Who runs it
Roma owns the live skill. Diggs does not comp. AI drafts the number; a person still makes the offer ([[datasift/acquisitions]]). Rehab / CapEx — [[datasift/methodology-rehab]]. Offer math — [[datasift/methodology-offer-math]].
