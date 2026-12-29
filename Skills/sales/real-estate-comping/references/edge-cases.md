# Comping edge cases (data-defined)

Keep growing this as live runs surface new traps. Code should encode what we can prove from SiftMap — not vibes.

## Investor vs market (personal name)
- LLC / corp buyer → investor / as-is (unless institutional → exclude).
- Individual buyer with `owner_info.total_properties >= 3` → treat as **investor (personal name)**, not market.
- Absentee + 2+ properties → soft investor.
- Example: REO/Fannie → “Joshua McCoy” with 1 property → **market**. Same name with 3–4 doors → **as-is investor**.

## Institutional / portfolio junk
- Progress Residential, Invitation Homes, banks, GSEs → never ARV/wholesale PPSF.
- Single-parcel sale price > ~$1.5M or PPSF outside ~$25–$400 → drop (bulk deeds).

## REO / foreclosure cycles
- Bank/GSE hold tagged FLIP in the classifier is **not** an investor flip.
- Resale to an individual → usually **market** (after portfolio check), not ARV.

## MLS sold / listed / pending
- Extra sweeps on `extra_mls_status: sold|listed|pending` in nbhd/zip.
- Sold MLS rows still go through tag + owner validation.
- Listed/pending are **asking context only** — median ask on subject GLA, never sold value.

## Days on market
- From `mls_history` Sold.`days_listed` when present.
- Avg DOM is context for hold-cost / liquidity — not a value input by itself.

## GLA / size (appraisal + CMA)
- **Sold comps first.** Prefer arms-length sales within **±350 sqft** of subject (`*`).
- **If a bucket has same-size solds → no GLA haircut.** Price off those sales (median $/sqft × subject GLA). Matched size = the overage rule does not apply.
- **If a bucket has no ±350 match** → sales-comparison style: adjust each smaller/larger comp toward subject at **marginal** GLA $/sqft (not full sale÷GLA). Rate = local price~GLA regression when ≥8 area sales, else **40% of avg PPSF** (AI/BPO starter band ~30–50%).
- Flag subject ≥20% off area-avg GLA at the **top** of the board (assessor / addition / wrong pocket).
- Also show **IF AREA-AVG SIZE** (same $/sqft × area avg GLA) as a reality check.

## Thin markets
- Prefer empty ARV/wholesale over invented flips.
- Expand radius/inventory first; don’t invent comps.
