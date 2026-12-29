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
- **No detail → medium.** Unknown CapEx does not pick a gut and adds $0. A gut means the drywall comes out.
- **The three prices are interior only.** Roof, HVAC, water heater, plumbing, electrical, and junk are not inside them. A working or insurable system stays out of every row.
- **Add a dollar on all three rows only when the dropdown says replace.** Unknown stays off the three prices and is named as a possible add-on. An empty CapEx Assessment folder shows the rough total and says to fill it in, or assume that total.
  - Roof: Needs Replacement. Insurable and Recently Replaced stay off.
  - HVAC: Needs Replacement. Working and Insurable stay off.
  - Water heater: Needs Replacement. Working and Recently Replaced stay off.
  - Plumbing: Needs Full Replacement, or galvanized. Known Issues stays off.
  - Electrical: Needs Panel Upgrade, or a fuse box. Known Issues stays off.
  - Junk: Yes - minor $1,500, Yes - significant $4,000. No stays off.
  - Soft floors Yes $2,500. Flood / mold Yes $5,000. Suspected stays off.
- Blank, Unknown, mortgage, timeline, and title fields are not rehab dollars.
- **Site extras** — pool, fence, rewire, flood/water damage when notes or photos say so.
- **Custom SOW alongside the matrix** — photos or dimensions → cheat-sheet line items. Compare to the matrix; don’t replace it.
- **CRM feeds underwriting** — CapEx / condition custom fields and message-board notes exist so estimates get more accurate, not so you skip the walk.
- **Rough MAO** — if ARV isn’t known, SiftMap estimatedValue can stand in (**label it Rough MAO**). Holding/financing/transaction costs are still out ([[datasift/methodology-offer-math]]). Walk before offering.

## Photos (optional)
Durable: upload interior/exterior to the property **Documents** tab. Optional Dropbox link or Discord images. Dimensions from the board, chat, or photo estimate (label `photo_estimate`). Tape measure beats guesswork for true room-by-room.

## Live skill
**Roma** runs `rehab-estimator` (`rehab_estimator`). Line prices and run steps live in that skill’s SKILL.md + `references/` (`custom-costs.md`, `photo-custom-sow.md`). Diggs does not rehab. AI drafts; a person walks and offers ([[datasift/acquisitions]]).

- Clear “run rehab on {address}” → run it.
- A standalone rehab run posts the rehab block on the record message board and in chat. One sentence in the channel. Do not paste the block again.
- Unclear → ask; don’t invent; don’t go silent. When done, ask if they need anything else, then wait.
