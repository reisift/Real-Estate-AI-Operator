---
name: trestleiq-number-score
description: "Deduplicate eligible US phone candidates and map verified TrestleIQ activity scores to dial priority."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2027-01-02: 0.0% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0028981 → $0.0028981).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: anthropic:claude-sonnet-5-5
  fallback: anthropic:claude-sonnet-5-5
---

# TrestleIQ Number Score

## Requirements and setup

Set TRESTLE_API_KEY and confirm that Phone Intelligence returns activity scores and line types. Check the per-number rate before submission. Scoring alone needs no tracing provider. Saving labels to Records needs DATASIFT_API_KEY. Pass results to the record finish step before adding phones. Where space is limited, omit Drop first, then Dial Fourth. Preserve existing numbers and review possible replacements separately. See [integration instructions](../../../guides/SKIP_TRACE_PROVIDERS.md#trestleiq).

## Workflow

## Operator chat

Use trestleiq_number_score only on a direct, authorized text turn. Start with action run and the exact Records preset for one eligible property. If the preset is larger, ask for a one-property preset or its exact property UUID. Use the same preset and property on every step. Never choose a sample automatically. A preview is not an order. Call ask_approval for just that preview. After the operator replies with the code on a later turn, repeat the identical arguments with commit true and confirm set to that code. Never supply your own approval. Status reads require no commit. A pending or uncertain order must never be resubmitted. Use action status to check progress.

A standalone search can finish with action save after its results are ready. In the multi-source playbook hold all external results until the requested providers finish, then score and preview one combined save. Native tracing updates the account itself. Verify it and save its labels separately. Scoring alone never authorizes another search. No background sales contact. Use the returned summary to explain holds. Do not claim assignments, integrations or billing are ready until verified. Never put a credential, full phone, provider payload or personal record in a model prompt. A preview grants no spending or CRM permission.

Use `number_score.preview` across the union of existing and approved provider phones. Normalize once per company and run. Exclude blocked contacts before submission. Quote by unique number. Pass the account’s verified dollar rate as a decimal string in `unit_usd`. Multiply before rounding to handle fractional-cent prices. Leave an unknown rate unpriced. A trusted worker calls `score_one` for each individually authorized number. Keep raw phone data out of chat. No extra add-ons.

81–100 Dial First, 61–80 Dial Second, 41–60 Dial Third, 21–40 Dial Fourth, 0–20 Drop. Unknown scores are Unscored. A score of zero is valid. Require verified line type as well. Retain source, relationship and dispositions separately. No score authorizes outreach. Only mark TrestleIQ Scored when at least one eligible phone exists and every required result is complete.

Use `number_score.tag_preview` for one property's approved numbers and private results. Pass conflicting or disconnected numbers as `held` even if they have a high score. The Records line type groups VoIP and toll-free with landlines. Retain the provider line type privately. The property tag is **TrestleIQ Scored**. Each retained phone gets one current dial tier as its scoring tag. Replace only the previous tier after verification. Keep the raw score out of tags. Drop never means delete. The preview makes no writes.

Apply the shared 4 W’s. Keep all existing phone source tags intact. TrestleIQ is a validator. Its score and dial tier never make it a source of the number. Record where and when scoring occurred in private activity history and return the verified outcome to the caller.

See [Multi Skip Trace and Score](../../../playbooks/multi-skip-trace-and-score.md) and [provider setup](../../../guides/SKIP_TRACE_PROVIDERS.md).
