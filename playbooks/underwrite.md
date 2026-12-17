# Underwrite (Roma)

Quick value or a full offer package for one address already in the DataSift account. **Not an employee.** Roma runs this playbook by calling skills. Bobby / a separate underwriter agent is not used.

## When to use which path

| Ask | Run | Posts to the record |
|---|---|---|
| "What are comps on …" | `real-estate-comping` alone | Comp summary (and optional workbook later) |
| "Who's buying around …" | `siftmap-buyer-finder` alone | Buyer list note |
| "What's rehab on …" | `rehab-estimator` alone | Rehab guesstimate note |
| "Quick underwrite …" | This playbook, **quick** | One short offer summary + `QUICK-SCREEN` tag |
| "Full underwrite …" | This playbook, **full** | PDF on Documents + underwriting summary + tags |

Standalone skills post their own notes. Inside this playbook, skills run **silent** for board spam; only the playbook writes the final note / PDF.

## Quick

1. Find the record (`find-record` / record lookup). Pull message board + fields for CapEx / asking / condition.
2. Comps — neighborhood-first; enough for rough ARV / as-is / wholesale anchor.
3. Light rehab matrix from CapEx + sqft if no photos (lipstick / medium / full gut).
4. Post one short summary to the message board. Tag `QUICK-SCREEN`. No PDF.

## Full

1. Same CRM pull.
2. Full comps waterfall + tag classifier (flip / wholesale / wholetail).
3. Rehab (CapEx from record/notes/photos when present).
4. Buyer finder (optional for dispo; not required for the offer math).
5. Build PDF. Upload to the record Documents tab. Message-board summary + `UNDERWRITTEN` / tier tags.
6. Optional Dropbox/Drive folder only if the operator has that set up — never required. Default store is the Sift record.

## Defaults (offer math)

Until the operator trains Roma otherwise: buy-side closing ~2%, sell-side ~9% of ARV, hard-money style 12% APR + points, holding buffer. CapEx and good/better/best rehab tiers come from the rehab skill + brain methodology pages.

## Delivery

- Discord by default; Slack if `CHAT_PLATFORM=slack`. Same gateway.
- Webhook on `new_lead` (later) fires this playbook through the same path.

## Helpers (not installed)

Pipeline / report scripts from the old Bobby drop live in `playbooks/underwrite-helpers/` while we remap them onto `clients/datasift_account.py`. Do not treat that folder as an agent.
