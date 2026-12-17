---
type: concept
created: 2026-12-15
updated: 2026-12-15
tags: [rehab, underwriting, capex, sow]
see_when:
  - rehab
  - renovation
  - repair estimate
  - scope of work
  - sow
  - capex
  - lipstick
  - full gut
---
# Rehab methodology (operator)

See also [[datasift/acquisitions]], [[datasift/methodology-comps]], [[datasift/methodology-offer-math]], [[datasift/courses]].

Rehab cost keeps offers honest. A pretty ARV with a fake repair number is how you buy a bad deal. Underwrite **interior work** and **CapEx** separately.

General principles below are team underwriting discipline — not a single-market brand.

## Why we do it this way
- **Matrix first (lipstick / medium / full gut)** — when you don’t have a room-by-room walk yet:
  - **Lipstick** ~$15/sqft — paint, hardware, fixtures, deep clean
  - **Medium** ~$25/sqft — kitchen/bath/flooring refresh
  - **Full gut** ~$50/sqft — heavy interior
  - Always buffer **× 1.10** (10% contingency) before MAO math
  - Unknown condition → show **all three** side by side
- **CapEx is add-on** — roof, HVAC, water heater, plumbing, electrical, junk. Mark each needs replacement / insurable (good) / unknown. Unknowns bump scenario risk and get flagged for inspection. Rough CapEx $ sit **on top of** $/sqft — don’t bury a roof inside paint SF.
- **Site extras** — pool, fence, rewire, flood/water damage when notes or photos say so.
- **Custom SOW alongside the matrix** — photos or dimensions → cheat-sheet line items. Compare to the matrix; don’t replace it.
- **CRM feeds underwriting** — CapEx / condition custom fields and message-board notes exist so estimates get more accurate, not so you skip the walk.
- **Rough MAO** — if ARV isn’t known, SiftMap estimatedValue can stand in (**label it Rough MAO**). Holding/financing/transaction costs are still out ([[datasift/methodology-offer-math]]). Walk before offering.

## Photos (optional)
Durable: upload interior/exterior to the property **Documents** tab. Optional Dropbox link or Discord images. Dimensions from the board, chat, or photo estimate (label `photo_estimate`). Tape measure beats guesswork for true room-by-room.

## Live skill
**Roma** runs `rehab-estimator` (`rehab_estimator`). Line prices and run steps live in that skill’s SKILL.md + `references/` (`custom-costs.md`, `photo-custom-sow.md`). Diggs does not rehab. AI drafts; a person walks and offers ([[datasift/acquisitions]]).

- Clear “run rehab on {address}” → run it.
- “Post it to the message board” → `commit_note=true`.
- Unclear → ask; don’t invent; don’t go silent. When done, ask if they need anything else, then wait.
