---
name: leads-overlay
description: "Rank their leads against the farm. Pulls the DataSift account first; pasted addresses when they share a list. A lead that already sold is a lost deal."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-21: 86.7% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.003278833 → $0.000435999).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---
# Leads overlay

**Use it when** they ask to rank their leads against the farm, or to see which leads already sold. Board hygiene stays Roma. Dropbox is not wired. Chat file drop is not wired; paste addresses or use the account.

**Tool:** `leads_overlay`, with `county`, two-letter `state`, and `property_type`. `source` is `account` unless they pasted addresses. Then pass `addresses` and `source` `file`.

Place each lead on a ZIP. Rank those ZIPs against the farm when farm rank is in the packet. A lead that already sold is not a live lead.

The digest posts under your reply. Copy numbers exactly. Do not turn this into call counts or note audits.

Read-only. Needs `DATASIFT_API_KEY`. Script: `scripts/leads_overlay.py`. Shared packet: `clients/market_packet.py`.
