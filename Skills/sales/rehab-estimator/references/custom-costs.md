# Custom rehab costs (cheat-sheet line items)

Use this file when building a **custom SOW from photos / dimensions** — in **addition** to the lipstick / medium / full_gut matrix, not instead of it.

Prices are **labor + materials**, investor-flip grade. Prefer operator overrides. Florida CapEx (roof/HVAC/WH/plumbing/electrical/junk) still come from the live CapEx baselines in the script — do not double-count them here.

**Source priority:** operator number → this cheat sheet → `real-deal-calibration.md` → `rehab-categories.md`.

---

## Interior (qty-driven)

| Key | Item | Unit | Mid $ | Notes |
|-----|------|------|------:|-------|
| `lvp` | LVP / LVT flooring | SF | 3.50 | +10% waste in the script. Premium $5.50 only if ARV > $300k / comps show it |
| `carpet` | Carpet | SF | 3.00 | Bedrooms typical |
| `tile` | Tile | SF | 12.00 | Baths / laundry |
| `paint` | Interior paint (all-in) | SF wall | 3.00 | Paintable wall SF ≈ GLA × 3.5 if not measured |
| `primer` | Primer | SF wall | 2.00 | ~50% of paint SF when stains/smoke/dark colors |
| `drywall_sf` | Drywall (new) | SF | 5.00 | Spot repairs; not full-house sheets by default |
| `drywall_punch` | Drywall punch | EA | 250 | Per occurrence |
| `kitchen_cabinets_lg` | Kitchen cabinets (larger rip+replace) | EA | 3900 | Most flips |
| `kitchen_cabinets_sm` | Kitchen cabinets (smaller / galley) | EA | 2900 | Galley or small |
| `countertop` | Countertop (granite-class lump) | EA | 2500 | Standard kitchen |
| `kitchen_fixtures` | Kitchen fixtures allowance | EA | 650 | Faucet/sink/disposal/pulls — do not over-itemize |
| `bath_full` | Full bath renovation | EA | 4000 | Per full bath |
| `bath_half` | Half bath refresh | EA | 1800 | Per half bath |
| `light_fixtures` | Light fixtures (whole house) | EA | 1000 | Lump |
| `outlets_switches` | Outlets / switches (whole house) | EA | 400 | Lump |
| `door_interior` | Interior door slab | EA | 220 | Damaged only |
| `door_exterior` | Exterior door | EA | 700 | Standard |
| `trim_misc` | Misc trim / shoe mold | EA | 500 | Whole-house lump |
| `window` | Vinyl window replace | EA | 550 | Count from photos — round down |
| `appliances_ss` | Appliance package (SS) | EA | 2950 | Fridge+DW+MW+stove |
| `appliances_wb` | Appliance package (W/B) | EA | 1800 | Budget package |
| `cleanup_light` | General cleanup | EA | 1000 | Cosmetic / not trashed |
| `demo_moderate` | Targeted demo + 1 dumpster | EA | 2500 | Kitchen/bath/flooring tear-out |
| `demo_full` | Gut demo + 2 dumpsters | EA | 4500 | Hoarder / fire / true gut |

## Exterior / site (qty or flag-driven)

| Key | Item | Unit | Mid $ | Notes |
|-----|------|------|------:|-------|
| `exterior_paint` | Exterior paint | SF wall | 2.50 | Or lump if unknown |
| `power_wash` | Power wash | EA | 350 | |
| `soffit_patch` | Soffit patch | EA | 100 | Per section |
| `fascia_patch` | Fascia patch | EA | 100 | Per section |
| `gutter_repair` | Gutter repair | EA | 125 | Per area |
| `fence_lf` | Fence wood 6ft privacy | LF | 28 | New; repair use ~$12/LF |
| `fence_repair_lf` | Fence repair | LF | 12 | |
| `pool_resurface` | Pool resurface / equipment risk | EA | 8500 | Not new pool |
| `landscaping_basic` | Basic curb appeal / landscaping | EA | 800 | |

## CapEx (do not re-price here)

Use the script CapEx baselines (FL mid): roof, HVAC, water heater, plumbing repipe risk, electrical panel, junk. Mark `good` / `needs_replacement` / `unknown` from photos, notes, or fields.

## Contingency

Custom SOW subtotal × **1.10** (same 10% as the matrix) unless the operator sets another rate. Pre-1970 / heavy unknown → call out 15–20% verbally; still show the 10% script buffer unless they override.

## How dimensions feed qty

| Dimension | Feeds |
|-----------|--------|
| `gla` | Paint wall SF default (×3.5); sanity vs matrix |
| `kitchen_sf` | Informational; cabinets still EA unless operator prices SF |
| `kitchen_size` | `sm` → `kitchen_cabinets_sm`, else `lg` |
| `bath_full` / `bath_half` | Bath line qty |
| `lvp_sf` / `carpet_sf` / `tile_sf` | Flooring (+10% waste on LVP/tile) |
| `paint_wall_sf` | Paint; else GLA×3.5 |
| `windows_replace` | Window EA |
| `doors_interior` / `doors_exterior` | Door EA |
| `fence_lf` | Fence LF |
| `demo` | `light` / `moderate` / `full` → cleanup/demo lines |

Unknown qty → omit the line or use a flagged allowance — never invent a precise SF from a blurry photo without labeling `source: photo_estimate`.
