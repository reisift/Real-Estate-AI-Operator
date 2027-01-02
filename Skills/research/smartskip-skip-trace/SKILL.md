---
name: smartskip-skip-trace
description: "Prepare and reconcile SmartSkip beta API searches for owners and possible relatives."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2027-01-02: 93.3% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.00337365 → $0.000226858).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# SmartSkip Skip Trace

## Requirements and setup

Set DATASIFT_API_KEY for Records and SMARTSKIP_KEY for an API-enabled account. Verify wallet, rate, name and property address. The old browser login is unnecessary. For standalone use call smart_trace.finish_record(item, day) after reconciliation. Preview a SmartSkip note and approved relationship tags. Use optional offline first-name hints only with a known relationship. If both providers are selected, defer the note and tag changes for the combined finish. See [integration instructions](../../../guides/SKIP_TRACE_PROVIDERS.md#smartskip-beta).

## Workflow

## Operator chat

Use smartskip_skip_trace only on a direct, authorized text turn. Start with action run and the exact Records preset for one eligible property. If the preset is larger, ask for a one-property preset or its exact property UUID. Use the same preset and property on every step. Never choose a sample automatically. A preview is not an order. Call ask_approval for just that preview. After the operator replies with the code on a later turn, repeat the identical arguments with commit true and confirm set to that code. Never supply your own approval. Status reads require no commit. A pending or uncertain order must never be resubmitted. Use action status to check progress.

A standalone search can finish with action save after its results are ready. In the multi-source playbook hold all external results until the requested providers finish, then score and preview one combined save. Native tracing updates the account itself. Verify it and save its labels separately. Scoring alone never authorizes another search. No background sales contact. Use the returned summary to explain holds. Do not claim assignments, integrations or billing are ready until verified. Never put a credential, full phone, provider payload or personal record in a model prompt. A preview grants no spending or CRM permission.

Start independently with `smart_trace.run(preset, limit=1)` for the exact Records preset. Preview only. A limit covers the entire preset. The private worker must re-check the same run, rate and approved plan before submission. One record uses a single JSON search. Two to 100 use one JSON batch. Save the receipt and scopes privately. Use `check_run` once per poll. Read all completed pages before matching the results. A completed batch can include failed records. If only counts are returned, hold those records for review.

Use `smart_trace.preview` on one private subject. Bind the normalized address, optional name, opaque reference, account, wallet hold and current rate to approval. One property can have more than one subject. Show the number of searches and the maximum hold. Reserve an idempotency key before submission. The authorized worker passes the stored body and key to `submit`. For batches use the client’s receipt and pagination methods. Never use a batch record ID as a search ID.

Call `reconcile` with the corresponding receipt and final row. Wait on queued/running. Hold ambiguous, deleted or incomplete results. Keep subject and relative candidates separate. Keep associates only as private exclusions across sources. A no-match completes a search without proving there are no relatives. Never infer family relationships or permission to contact. No automatic fallback to the web app.

Follow the shared 4 W’s. After all required subjects are verified, mark the property **SmartSkip Skipped** and tag each retained number returned by this provider **SmartSkip**, including a match that already exists. Preserve all earlier sources, scores and dispositions. A confirmed no-hit earns only the property tag. Hold failed, uncertain or incomplete results. Bind the private result to the original account, property, owner and search reference. Verify saved changes and report the next destination to the caller. The caller decides what runs next.

See [Multi Skip Trace and Score](../../../playbooks/multi-skip-trace-and-score.md) and [provider setup](../../../guides/SKIP_TRACE_PROVIDERS.md).
