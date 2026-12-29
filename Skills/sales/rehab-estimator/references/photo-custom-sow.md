# Photo → custom SOW (alongside the matrix)

Photos are **optional**. The live tool always runs the lipstick / medium / full_gut matrix + CapEx. When photos and/or dimensions exist, also build a **custom line-item SOW** priced from `custom-costs.md` and show both.

---

## Where photos can come from (any one is enough)

1. **DataSift property Documents** (preferred for durable deals)  
   Add the property to the Sift account → upload interior/exterior photos (or a zip) on the record’s **Documents** tab. The agent lists them via `datasift_account` `record-documents` / the rehab tool’s document scan when the address is in-account.

2. **Dropbox link** (optional, not required)  
   Paste a shared folder or file link in Discord / on the message board / as `dropbox_url` on the tool. Agent opens or asks the operator to confirm contents. No Dropbox API is required for v1 — the link is stored on the board note and in the digest so the SOW is traceable.

3. **Discord / chat attachments**  
   Operator drops images in `#roma` (or the thread). Agent reviews them in-thread, then calls `rehab_estimator` with `mode=custom` (or default) plus `dimensions` / `scope` / `photo_notes` derived from what it saw.

4. **Message board notes**  
   Dimensions and condition already written on the record (“kitchen 12x10”, “2 full baths need gut”, “pool needs resurface”) are parsed by the script and merged with operator args.

---

## Interior vs exterior pass

Walk photos like a contractor — room by room, then outside.

**Interior:** kitchen, each bath, living, bedrooms, hall, laundry, mechanicals (panel, WH, HVAC closet), flooring type/condition, paint, water stains, soft floors, knob&tube / panel type.

**Exterior:** roof sightlines, siding, windows, entry doors, driveway, fence, pool, landscaping, soffit/fascia, gutters.

For each visible need, pick a `custom-costs.md` key and a qty. CapEx systems → CapEx statuses, not interior $/sqft double-count.

---

## Dimensions — sources and precedence

Highest wins:

1. Operator tool args (`dimensions` object) or explicit chat numbers  
2. Message board / custom-field text the script parsed  
3. Photo estimate by the agent (label `source: photo_estimate`)  
4. Fallbacks: GLA from SiftMap; paint walls = GLA × 3.5; bath count from subject beds/baths if baths known

### Accepted dimension fields

| Field | Meaning |
|-------|---------|
| `gla` | Living sqft |
| `kitchen_sf` | Kitchen floor SF (optional) |
| `kitchen_size` | `sm` or `lg` (cabinets line) |
| `bath_full` / `bath_half` | Counts |
| `lvp_sf` / `carpet_sf` / `tile_sf` | Flooring SF |
| `paint_wall_sf` | Paintable wall SF |
| `windows_replace` | Count to replace |
| `doors_interior` / `doors_exterior` | Counts |
| `fence_lf` | Fence linear feet |
| `demo` | `light` / `moderate` / `full` |
| `appliances` | `ss` / `wb` / `none` |
| `source` | `operator` / `notes` / `photo_estimate` / `mixed` |

### Note patterns the script already looks for

Examples that belong on the board or in chat:

- `kitchen 12x10` or `kitchen 120 sf`  
- `lvp 900` / `carpet 400 sf`  
- `2 full baths` / `1 half bath`  
- `replace 6 windows`  
- `fence 40 lf`  
- `dimensions: ...`

If only photos exist and sizes are unclear: estimate conservatively, set `source: photo_estimate`, and say so. True precision needs a tape or plans — future SOW playbook can tighten this.

---

## Output shape

Always:

- Matrix (good / better / best → lipstick / medium / full_gut) + CapEx + site extras + Rough MAO rules  

When custom inputs exist, also:

- Line items from `custom-costs.md` × qty  
- Custom subtotal × 1.10 contingency  
- Side-by-side: custom buffered vs recommended matrix buffered (+ CapEx)  
- Flag if custom ≫ matrix (over-scope?) or ≪ matrix (under-scope / missing rooms?)

Custom does **not** replace the matrix. Underwriting still sees the band; custom is the photo-backed scope.

---

## Agent reply rules

One short paragraph on top of the digest: custom buffered $ (if any), matrix recommended $, CapEx add-on, photo source used (Documents / Dropbox / Discord / notes), Rough MAO caveat if estimatedValue. Offer: “drop more photos on the record or a Dropbox link and I’ll tighten qty.” Do not invent SF that fight the tool output.
