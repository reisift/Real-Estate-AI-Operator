---
name: underwrite
description: "Quick or full underwrite for one address: comps, rehab, Rough MAO, and on full the holding-and-financing MAO, a buyer list, and a PDF. Posts the note, tags, and PDF to the DataSift record when the operator asks for the underwrite."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-29: 82.2% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002063433 → $0.000367203).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Underwrite

**Use it when** they ask to underwrite an address, for a quick screen, or for a full offer package. Comps alone is `real_estate_comping`. Rehab alone is `rehab_estimator`. Buyers alone is `siftmap_buyer_finder`.

**Tool:** `underwrite`, with `address` and `mode` (`quick` by default, `full` when they say full, offer package, or report). Optional `arv` when they give their own ARV, `buyers` false to skip the buyer list on full, `refresh` to re-pull comps and rehab.

## Steps the tool runs

1. **Comps:** ARV from flip resales, as-is, and what flippers paid (the wholesale anchor). If comps already ran on this address in the last 6 hours, it reuses them.
2. **Rehab:** lipstick, medium and full gut, plus the CapEx the record flagged. It also reuses a rehab run from the last 6 hours, unless the operator's saved prices changed since.
3. **Rough MAO:** ARV x 70% - rehab - $15k fee, or the operator's own percentage and fee from their price book. With no comp ARV, the SiftMap estimate stands in, and the note says so.
4. **Full only:**
   - Holding and financing MAO: rehab months by tier, market months from comps days on market, 1 closing month. Unless their price book says otherwise: 12% APR + 2 points on price and rehab, $400/mo carrying, 2% buying, 9% selling, flipper profit 20% of ARV.
   - The buyer list for the ZIP (up to 250 paid opens). Investors who bought the comps go first, flagged `bought_comp`, even when the comp sat outside the ZIP or the 6-month window. No extra opens; comps already pulled them.
   - A PDF report.
5. **Record:** when the operator asked for the underwrite themselves, it writes to the DataSift record:
   - Quick: the note and the `QUICK-SCREEN` tag.
   - Full: the PDF on the Documents tab, the note, `UNDERWRITTEN`, and the rehab tier tag (`UW-LIPSTICK`, `UW-MEDIUM`, `UW-FULL-GUT`).
   - An address that is not in the account gets nothing written; the result says so.

The PDF also posts in chat. Usage: comps open neighbor records, and full opens the buyer sweep.

Comps and rehab are steps. If either is switched off for you, the result is `blocked` and nothing ran: say which one. If the result has `not_posted`, you're set to read only with underwrite: give the numbers and say they aren't on the record.

## Reply

The note and the write results show under your reply. Reply in exactly two sentences:

1. `offer.label` and `offer.amount` (Rough MAO on quick, Wholesale MAO on full), plus "from the SiftMap estimate" when `arv_source` is `estimate`. Never call that ARV verified.
2. "It's on the record"; or "It is not on the record" with the reason from `write_lines` (not in the DataSift account: add the record first); or "The PDF failed; the rest is on the record". Write status comes only from `writes`.

Don't describe the math or retype the block. The note already says Rough MAO leaves out holding, financing and closing, and that a person walks the property and states the offer.

Needs `DATASIFT_API_KEY`. Script: `scripts/underwrite.py`. Math and PDF: `clients/deal_packet.py`. Needs `real-estate-comping` and `rehab-estimator` installed on the same agent.
