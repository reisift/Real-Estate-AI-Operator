---
name: datasift-skip-trace
description: "Check an exact Records preset for native DataSift tracing. Reconcile completed activity before the next source."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2027-01-02: 94.1% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.00423695 → $0.00025092).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# DataSift Skip Trace

## Requirements and setup

Set DATASIFT_API_KEY. Confirm permission to read Records, trace, read activity and tag results. Select a saved list-scoped preset with a single owner. Check unlimited coverage or the exact provider quote. No other provider is required. See [integration instructions](../../../guides/SKIP_TRACE_PROVIDERS.md#datasift).

## Workflow

## Operator chat

Use datasift_skip_trace only on a direct, authorized text turn. Start with action run and the exact Records preset for one eligible property. If the preset is larger, ask for a one-property preset or its exact property UUID. Use the same preset and property on every step. Never choose a sample automatically. A preview is not an order. Call ask_approval for just that preview. After the operator replies with the code on a later turn, repeat the identical arguments with commit true and confirm set to that code. Never supply your own approval. Status reads require no commit. A pending or uncertain order must never be resubmitted. Use action status to check progress.

A standalone search can finish with action save after its results are ready. In the multi-source playbook hold all external results until the requested providers finish, then score and preview one combined save. Native tracing updates the account itself. Verify it and save its labels separately. Scoring alone never authorizes another search. No background sales contact. Use the returned summary to explain holds. Do not claim assignments, integrations or billing are ready until verified. Never put a credential, full phone, provider payload or personal record in a model prompt. A preview grants no spending or CRM permission.

Use `native_trace.run(preset, limit=1)` with the exact saved Records preset title or UUID. Limit is a ceiling on the whole selection. It never means the first N. The preview-only CLI accepts the same title and optional `--limit`. Supply a custom list and a blank-status prospecting queue. Always check the actual status, tags and owner trace history. Unrecognized criteria, missing history, suppressed rows, scope changes or a count mismatch hold the entire batch.

Show the operator the title, size, record reference, cost and uncertainty. The dry run can return only a count. Check the connected account’s active Unlimited Skiptracing entitlement each time. Separate the expected incremental charge from any explicit provider quote. A count alone grants no spending authority. If both rate and coverage are unknown, ask before proceeding. DataSift credits and SiftMap property usage are different. Never infer free service from past runs.

A future registered adapter must use the shared preview reservation, exact approved digest and a later typed code. The private worker supports one explicitly quoted zero-cost pilot. For count-only dry runs, an operator can explicitly accept verified included tracing on exact IDs within the preset. Check the active subscribed plan and free feature together. Run one property first. Only after verifying its result may a separately confirmed selection of up to 25 proceed. Reconcile a batch against the matching activity and per-owner results individually. No direct commit via CLI. Check activity and use `inspect_record` on the same ID. A job receipt, an old phone, and a no-hit are distinct. Do not mark success or apply completion tags merely because a request returned.

## Tag the results

Keep the receipt inside the private worker. Call `tag_results(receipt, verified)` to check the exact activity. A pending activity costs one feed read. For a count receipt without an ID, keep the private monitor state. Use trace_monitor.poll_native to match the owner event to the exact job and verify its phones. On pending, persist the next check and wait. An ambiguous result or partial job requires reconciliation. Never order a second trace to repair tagging.

Only a trusted result reader or a supervised operator can supply `verified`. Require the same `trace_scope` (account, activity, property and owner), an explicit `outcome` of `hit` or `no_hit`, and a list of `numbers` returned **by that trace**. An empty list requires a confirmed no-hit. Never let chat or a model construct these inputs. Do not infer source from all current phones, a before/after difference, or an empty preset. Automatic result collection and background polling are still pending.

Show the missing counts and labels. On a separate approval of the full preview, the private worker can call `tag_results` with `commit=True` under the shared approval reservation. One property-scoped phone request adds **DataSift** to all missing, matched numbers. Verify that before marking the property **REISift Skipped**. Accept an existing **DataSift Skipped** equivalent. A verified no-hit gets only the property tag. Keep other source tags, tiers and phone dispositions. If a write is uncertain, read back before retrying. Only a verified result ends this skill. The caller chooses what runs next.

For manual phone tagging, pass an approved private CSV stream opened with newline="" instead of committing. The two columns are Phone Number and Phone Tag. Keep the file out of chat and git. Upload by number only after checking shared numbers, then recheck the record and handle any remaining property tag. Export alone never proves completion.

See [Multi Skip Trace and Score](../../../playbooks/multi-skip-trace-and-score.md) and [provider setup](../../../guides/SKIP_TRACE_PROVIDERS.md).
