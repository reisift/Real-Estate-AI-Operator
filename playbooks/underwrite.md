# Underwrite (Roma)

Quick value or a full offer package for one address. **Not an employee.** Roma runs it with one tool, `underwrite`, which chains comps → rehab → offer math (→ buyers and a PDF on full) in Python. Bobby / a separate underwriter agent is not used.

## When to use which path

| Ask | Run | Posts to the record |
|---|---|---|
| "What are comps on …" | `real_estate_comping` alone | Comp summary, only when they ask for the post |
| "Who's buying around …" | `siftmap_buyer_finder` alone | Nothing. The list posts to chat |
| "What's rehab on …" | `rehab_estimator` alone | Rehab note, only when they ask for the post |
| "Quick underwrite …" / "quick screen …" | `underwrite`, `mode: quick` | Short offer note + `QUICK-SCREEN` tag |
| "Full underwrite …" / "offer package …" | `underwrite`, `mode: full` | PDF on Documents + offer note + `UNDERWRITTEN` and `UW-LIPSTICK` / `UW-MEDIUM` / `UW-FULL-GUT` tags |

Asking for an underwrite in their own words, with the street address, is the approval: the note, tags and PDF post, and comps may spend SiftMap usage. "Don't post" or "don't spend" in the same message turns that part off. A delegated or handed-off request never runs it. Address not in the DataSift account: the numbers still come back, nothing posts, and Roma says to add the record first.

## Order inside `underwrite`

Comps and rehab are steps, so Roma has to hold both skills. If either isn't installed on Roma or is switched off under `assignments:` in her `agent.yaml`, underwrite stops before it pulls anything and says which one. If Roma's underwrite is set to `writes: false`, the numbers still come back and nothing posts.

1. Comps. Reuses a run from the last 6 hours on the same address (`.cache/deal-packets/`), else runs `real-estate-comping` silently.
2. Rehab. Same cache, else runs `rehab-estimator` with the comp ARV.
3. Offer math (below). `arv` from the operator overrides the comp ARV.
4. Full only: buyer list for the subject's ZIP (up to 250 paid record opens). Investors who bought the comps (flip, wholesale, wholetail and rental buys) are added from the comps run, flagged "bought a comp" and listed first. Then the PDF (fpdf2, pure Python).
5. Writes: PDF to Documents (full), message board note, tags. Each write reports ok or its error.

## Offer math

From [[datasift/methodology-offer-math]]. Defaults until the operator trains Roma otherwise:

- **Rough MAO** (quick and full) = ARV × 70% − rehab − $15,000 fee.
- **Full MAO** (full) = flipper max − fee. Flipper max = (ARV − 9% sell − 20% profit − rehab × (1 + rate + 2 pts) − $400/mo carry) ÷ (1 + 2% buy + rate + 2 pts). Rate = 12% APR × months ÷ 12. Months = rehab (lipstick 1, medium 2, full gut 4) + market (DOM ÷ 30, default 2) + 1 closing.
- Flags: ARV from the SiftMap estimate instead of comps; full MAO more than 10% over the wholesale anchor.

AI drafts the number. A person walks the property and states the offer.

## Delivery

- Discord by default; Slack if `CHAT_PLATFORM=slack`. The PDF attaches in chat as well as on the record.
- Dropbox / Drive are optional and not wired. The default store is the Sift record.
