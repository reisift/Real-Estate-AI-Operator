# Zillow unlock (optional) — how it links into comps

**Status:** not wired. Primary path is SiftMap only. Turn this on later when a Zillow (or similar MLS-sold) key exists.

Zillow is **not** a second comps engine. It is a thin enrichment pass after the SiftMap waterfall. Most of what it finds should already be in SiftMap; the value is catching lag and topping up **general market / non-investor** sales.

## Flow

1. Pull recent solds near the subject from Zillow (same GLA / type / radius discipline as the SiftMap sweep).
2. For each Zillow sold address, resolve it in **SiftMap** (autocomplete → detail / owner history).
3. **Dedupe:** if that property (or that sale) is already in our ARV / market / as-is / wholesale set → **ignore**.
4. If it is **new** to our set:
   - Default bucket: **Market (general sales)** — homeowner / listed sale. We usually do not know flip status from Zillow alone.
   - Check SiftMap owner history:
     - Current owner looks like an **investor** (corp / multi-prop / absentee) → their **buy** is the wholesale leg. That buy often already appears as a **pending investor** transaction in SiftMap; if so, we already have it — do not double-count.
     - Assessor / SiftMap **not updated yet** (Zillow shows sold, deed lag) → may surface a fresh investor buy that SiftMap has not ingested. Add carefully; prefer pending-investor signals already on SiftMap when both exist.
5. Do **not** invent ARV from Zillow list/sold alone without a SiftMap flip chain. Flip ARV + wholesale still come from SiftMap `sale_history` + `tag_classifier`.

## What Zillow actually adds

| Adds | Does not replace |
|---|---|
| Extra **non-investor** retail sales → market average | Flip detection / ARV math |
| Rare **investor buys** not yet on assessor → SiftMap lag fill | Pending investor sweep already on SiftMap |
| Confirmation a sale hit the open market | Photo/condition rehab (still manual / other skill) |

Expect **modest lift**, not a new valuation. If SiftMap coverage is strong, Zillow may add little after dedupe.

## Implementation notes (when building)

- Gate behind env / unlock flag; never require Zillow for the skill to run.
- Same radius ladder and asset-class filters as SiftMap.
- Match on address / APN / dataflik id before merge.
- Log `source: zillow+siftmap` on any row that entered via this path.
- Document live endpoints in `reference/` from the vendor docs — do not invent.
