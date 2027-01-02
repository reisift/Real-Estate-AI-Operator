---
name: directskip-skip-trace
description: "Prepare DirectSkip searches and reconcile confirmed responses against a submitted subject."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2027-01-02: 0.0% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.00279025 → $0.00279025).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: anthropic:claude-sonnet-5-5
  fallback: anthropic:claude-sonnet-5-5
---

# DirectSkip Skip Trace

## Requirements and setup

Set DATASIFT_API_KEY for Records and DIRECTSKIP_API_KEY for the provider. Confirm billing, the public outbound IP and both addresses. Use the [access email template](../../../guides/SKIP_TRACE_PROVIDERS.md#directskip-access-email). For standalone use call direct_trace.finish_record(item, day) after reconciliation. Preview one DirectSkip note and use Relative for relationships the provider did not identify. Leave out missing addresses. If both providers are selected, defer the note and tag changes for the combined finish. See [integration instructions](../../../guides/SKIP_TRACE_PROVIDERS.md#directskip).

## Workflow

## Operator chat

Use directskip_skip_trace only on a direct, authorized text turn. Start with action run and the exact Records preset for one eligible property. If the preset is larger, ask for a one-property preset or its exact property UUID. Use the same preset and property on every step. Never choose a sample automatically. A preview is not an order. Call ask_approval for just that preview. After the operator replies with the code on a later turn, repeat the identical arguments with commit true and confirm set to that code. Never supply your own approval. Status reads require no commit. A pending or uncertain order must never be resubmitted. Use action status to check progress.

A standalone search can finish with action save after its results are ready. In the multi-source playbook hold all external results until the requested providers finish, then score and preview one combined save. Native tracing updates the account itself. Verify it and save its labels separately. Scoring alone never authorizes another search. No background sales contact. Use the returned summary to explain holds. Do not claim assignments, integrations or billing are ready until verified. Never put a credential, full phone, provider payload or personal record in a model prompt. A preview grants no spending or CRM permission.

Start independently with `direct_trace.run(preset, limit=1)` for the exact Records preset. Preview only. The approved worker sends one JSON request per subject and checkpoints each response before the next. Match the returned reference to the original property and owner. An empty result code with no contacts stays unresolved. Pause before processing additional rows and never replay a whole paid preset.

Use `direct_trace.preview` with one private owner, both addresses and an opaque correlation reference. Do not send another provider's contact data. Show the number of searches and current cost ceiling. A trusted worker checks the exact saved request before `submit`. Reconcile the response against the original reference. Require a single confirmed CI result. Hold multiple candidates, unknown codes, unrelated subjects, ambiguous responses and billing errors for review. A missing response is never permission to retry.

Compare against SmartSkip's exclusions before retaining new contacts. Names alone cannot verify a relationship. DirectSkip-only relatives have no verified mailing address or specific relationship. Do not copy the primary contact's address onto them.

Follow the shared 4 W’s. After all required subjects are verified, mark the property **DirectSkip Skipped** and tag each retained number returned by this provider **DirectSkip**, including a match that already exists. Preserve all earlier sources, scores and dispositions. A confirmed no-hit earns only the property tag. Hold failed, uncertain or incomplete results. Bind the private result to the original account, property, owner and search reference. Verify saved changes and report the next destination to the caller. The caller decides what runs next.

See [Multi Skip Trace and Score](../../../playbooks/multi-skip-trace-and-score.md) and [provider setup](../../../guides/SKIP_TRACE_PROVIDERS.md).
