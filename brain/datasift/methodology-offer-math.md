---
type: concept
created: 2026-12-15
updated: 2026-12-15
tags: [underwriting, mao, offer, arv, wholesale]
see_when:
  - mao
  - max allowable
  - offer math
  - 70 percent
  - wholesale fee
  - underwrite
  - underwriting
---
# Offer math (operator)

See also [[datasift/acquisitions]], [[datasift/methodology-comps]], [[datasift/methodology-rehab]].

General underwriting math taught for honest wholesale / flip offers. Market-agnostic — tune numbers to the operator’s buy box when [[business]] is filled.

## Three numbers on every deal
1. **ARV** — what it sells for fixed up ([[datasift/methodology-comps]]).
2. **As-is** — what it sells for in current / rental condition.
3. **Wholesale / acquisition** — what flippers have been **paying to buy** (not ARV × a guess).

How you plan to exit (wholesale, flip, rental, terms) sets which number matters most.

## Standard MAO (when you have rehab)
**MAO ≈ ARV × 70% − buffered rehab − minimum wholesale fee ($15k default).**

- Rehabber economics often want ~**20% of ARV** profit plus ~**9%** for sell-side costs ≈ **~30%** of ARV reserved — the 70% rule is a fast screen, not a religion.
- Minimum wholesale fee **$15,000** unless the operator sets another floor. Bigger ARVs: flippers still want percentage profit, but not always a flat 20% in cash on a $500k house — risk and hold matter.
- **No condition info:** a **light wholesale** screen can use a tighter ARV haircut (e.g. ARV × **60%** − fee) and/or chart lipstick / medium / full gut side by side ([[datasift/methodology-rehab]]).

## CapEx and rehab
Interior $/sqft (lipstick $15 / medium $25 / full gut $50 × GLA × **1.10** contingency) is **not** CapEx. Roof / HVAC / water heater / plumbing / electrical / junk sit **on top**. Unknown CapEx → flag and bump risk. Detailed line items when photos/dimensions exist — still show the matrix beside them.

## Holding / financing (full underwrite)
When doing a full deal picture (not just Rough MAO): cost of money (~12% APR class default), rehab months + marketing DOM (from renovated comps when available), simplified carrying (~$400/mo all-in taxes/insurance/utilities unless itemized). Buying ~2% of purchase; selling ~9% of ARV — operator defaults; override when they give real numbers. **Rough MAO** from comps/rehab tools intentionally **omits** these — say so.

## Mortgage arrears
Seller typically pays the loan from proceeds. Opening offer is about **payoff + cash to seller**, not netting arrears out of the offer as if the buyer absorbs the lien silently — unless counsel/title says otherwise.

## Discipline
Underwrite to **your** standards even when competing offers look hotter; then decide what to offer and give the seller honest advice. AI drafts; a **person** states the number ([[datasift/acquisitions]]).

## Live skills
- Comps → Roma `real-estate-comping` ([[datasift/methodology-comps]])
- Rehab → Roma `rehab-estimator` ([[datasift/methodology-rehab]])
- Quick screen or full offer package → Roma `underwrite` (the underwrite playbook: comps, rehab, this math, buyers and PDF on full)
- Buyers → Roma `siftmap-buyer-finder`
