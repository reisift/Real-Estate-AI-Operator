# Multi Skip Trace and Score

**Owner — Diggs. One property per approved chat run.** You own the request through the final report. Explain the next step and identify missing tools. Until the provider skills are installed, stop at guidance and verified read-only checks. Never submit through generic account access, ask for keys in chat, or claim a search ran because a preset or approval exists.

Use this strategy from Obituary, First to Market or another qualifying Records folder. Quinn prepares or fixes presets and hands you the account, preset and selection criteria. You resolve the scope, present costs, request approvals, track each provider and report exceptions. Return the verified outcome to the requesting agent or operator. If they asked only for scoring, leave all three tracing sources alone. When a result is uncertain, tell them what you could verify and ask one specific question.

## Setup checklist

Read the [provider requirements](../guides/SKIP_TRACE_PROVIDERS.md#before-starting). Choose only the integrations you use. Every Records workflow needs DATASIFT_API_KEY, the named preset and approved access to that account. Check the native plan, SmartSkip API access and wallet (SMARTSKIP_KEY), DirectSkip billing and worker IP approval (DIRECTSKIP_API_KEY), and TrestleIQ Phone Intelligence (TRESTLE_API_KEY) as applicable. Use the [DirectSkip email draft](../guides/SKIP_TRACE_PROVIDERS.md#directskip-access-email). Confirm rates, total budget, operator, first property and private review destination.

Each external trace skill can prepare its own post and phone relationship labels. For both providers together collect the results before writing. Use one combined finish_record call as described in [writeback](../guides/SKIP_TRACE_PROVIDERS.md#standalone-and-combined-writeback). Review inferred family labels and score the unique phone set first. Never send more than 30 phones per owner. Leave out Drop first, then Dial Fourth, before higher tiers. Do not remove existing phones.

## Select the skills for this job

Diggs owns every tracing and validation step. Customize this ordered list for the business. This recipe grants no permissions.

~~~yaml
sources:
  - datasift-skip-trace
  - smartskip-skip-trace
  - directskip-skip-trace
validator: trestleiq-number-score
~~~

Ask which sources the operator uses and whether they want new traces, gap filling or scoring only. Offer the configured order. For example, DataSift and DirectSkip followed by TrestleIQ is a valid two-source plan. A scoring-only request uses existing phones and zero tracing sources. A different reviewed tracing skill can be added to the list. A replacement validator must define its own score scale, missing-result rules and destination tags.

Check the selected skills against the owner's active assignments, credentials and budget before ordering. Explain any missing step and offer a manual handoff. Never silently substitute, skip or charge for an omitted source. Reconcile completed sources per subject. For a new provider require the account, run and subject reference, verified completion state, source label, candidate data, exclusions and cost. Update the source tags and next-preset conditions with Quinn before using the changed recipe. Do not require an unused provider's completion tag. Score once after the selected sources finish.

## Start the conversation

> “Diggs, preview Multi Skip Trace and Score for the Ready to Skip preset in my prospecting folder. Show me who has already been traced, how many searches we need and the maximum cost. Don't submit anything.”

Resolve the exact account, folder and preset. Ask only for missing decisions. Confirm the budget by provider, permitted contact types, minimum tier to add and destination for review. Choose a single record for a pilot. Explain which steps need a human. Return only aggregate counts and safe record references in chat.

## Choose the starting point

| What the operator has | Start here |
|---|---|
| New Records preset | Check DataSift history first. A SiftMap import can still be processing. |
| Completed native trace | SmartSkip API when beta access is available. Otherwise use a human-reviewed SmartSkip export. |
| SmartSkip export | Match each subject privately to an exact record. Preserve existing trace evidence. Skip a second SmartSkip charge. |
| Existing SmartSkip data on a record | Confirm completion and recover the prior relative and exclusion information. Start at DirectSkip. |
| All sources complete with unscored phones | Score missing numbers only. |

A stage can be manual. Record who completed it, which IDs were covered and where the result was verified. A prepared file, a submitted request or a tag alone cannot prove completion.

## Default run order when all four skills are selected

1. **[DataSift Skip Trace](../Skills/research/datasift-skip-trace/SKILL.md)**. Start with the owner on deed. Freeze the property IDs, company, connection and preset. Check existing work, suppression, status and actual skip history. No tracing of leads inadvertently returned by an exclusion. If anything is ambiguous, hold the batch and ask for a corrected selection. Preview the native selection. Confirm one pilot before any charge or change. Wait for the corresponding activity to finish, then check the same IDs and actual owner results. Keep a completed zero-hit separate from an unfinished job. Have the DataSift skill verify its source tags. A matched phone gets **DataSift**, and a completed property gets **REISift Skipped** or its existing equivalent. Hold uncertain results before moving on.
2. **[SmartSkip Skip Trace](../Skills/research/smartskip-skip-trace/SKILL.md)**. Identify the intended subject and address. Submit only approved searches. Preserve the private reference and receipt. Poll to a terminal outcome. Separate subjects, relatives and excluded associates. Treat relationships as reported leads for research. Keep the excluded people out of the next source's proposed additions.
3. **[DirectSkip Skip Trace](../Skills/research/directskip-skip-trace/SKILL.md)**. Use the owner name and both property and mailing addresses. Match the receipt and subject. Hold ambiguous matches. Keep overlapping phones once with both source labels. Flag new, unmatched relatives for verification. A matching surname alone cannot establish kinship.
4. **[TrestleIQ Number Score](../Skills/research/trestleiq-number-score/SKILL.md)**. Combine eligible existing phones with all selected returns. Normalize and deduplicate before quoting. If there are no candidates, route to Skip No Numbers. Otherwise show the exact scoring count and estimated ceiling. Obtain separate approval if the original budget does not cover the exact set. Check line types and scores. Keep incomplete numbers pending.

## Make each handoff verifiable

Use a private run record keyed by company, connection, run, property, owner and stage. Save the selection, provider request reference, latest state, cost and completion evidence. Store sensitive results only in the approved customer system. Freeze the exact approved inputs. If the account, price or selection changes, pause. Resume only missing work. Reconcile uncertain submissions before any retry.

Before launching, show the maximum by provider using the operator's current plan. DataSift credits, SmartSkip wallet holds, DirectSkip charges and Trestle queries use different billing units. Unknown rates require an answer. Never assume a promotional price. Split a large approved selection into small resumable jobs. A one-record approval never covers the rest.

## The 4 W’s at every handoff

Preserve the original list and phone sources, every verified provider step and the next eligible destination. **When did it happen?** Use the date each provider completed its trace, even if you upload the results later. Keep the private activity reference for verification. See the [shared DataSift Brain](../brain/datasift/account-actions.md). New providers must define both a property completion tag and a phone source tag before use. Apply the same rules to manual uploads. Deduplicate by number within the owner and union the sources that actually returned it. Never use a score as proof of source.

## Keep the history for weekly phone results

For every verified provider match, including an existing phone, preserve its source and match time. Keep the time each tag or tier changed, the previous and new values, the private account, owner and phone reference, and the activity ID. Preserve corrections and earlier tiers when rescoring. Keep this history in approved private storage. Do not save phone numbers in the shared Brain.

Quinn will need the tags effective at each call or status change to compare provider combinations. If only current tags are available, flag the gap. The weekly report and historical snapshots are planned. This draft does not capture them automatically.

## Back in Records

- Preserve correct numbers, primary selections, notes, manual corrections, DNC, opt-outs and prior source evidence. Skip Do Not Market and Recently Sold. Never clear dispositions or reset attempts. A reachable number does not authorize a call.
- Preview the final set before writing. Use the team's working limit of 30 phones per owner and confirm it for the target account. Rank within the limit before adding anything. Hold conflicts rather than evict existing numbers. On each retained phone keep distinct source tags, a single dial tier, line type and supported relationship. Keep names off tags.
- Show one combined note per property for review. Group the subject and verified relationships, use last four digits only, omit unknown addresses and include a dated no-result note if appropriate. Reconcile existing notes before posting again. Never send raw results to a channel.
- Verify source completion individually. Map native completion to the account's actual tag, often **REISift Skipped**. Apply **SmartSkip Skipped** and **DirectSkip Skipped** only after verified completion. Use **TrestleIQ Scored** on the property only when at least one number was scored and all required results are complete. The phone gets only the current scoring tier (Dial First, Dial Second, Dial Third, Dial Fourth or Drop) alongside its existing sources. Never add a TrestleIQ source label or a numeric score tag. Check new numbers individually even on a previously scored property. Keep failed, ambiguous and unscored work visible.
- Read the pilot back. Show counts, exceptions, resulting queue and cost. Ask the operator to check it in Records before approving any remainder. Never advance by relabeling unfinished work. Report submitted, pending, completed, failed, no-hit, overlap, unique scored, added and held separately.

For the default Obituary recipe, the example queues are 10 → 11 → 12 → 13. A fully exhausted property may need immediate research. The parent strategy controls the 90-day first-call minimum and all outreach decisions. Completion of this playbook never starts a campaign.

## Running the playbook in chat

Use the same preset and optional property UUID on every step, in the same conversation with the same operator. Start a new selection only after closing the current job. A handoff can suggest the workflow. The operator must request the actual trace directly in text.

1. Call the selected provider with `action=run`. Ask for approval of that preview alone. Use the code only after the operator types it on a later turn. The native order can add phones to the record. Only free or verified included native orders are supported.
2. Use `action=status` to check progress. For a completed native job preview `action=save`, then ask separately before applying source labels. A shrinking queue proves nothing.
3. For SmartSkip or DirectSkip alone, preview the save when ready. For both together, collect both results and optionally run scoring before saving. Use `action=save` on the last selected tool to preview the single combined note and tags. A separate approval covers that exact save. Saving closes the external run.
4. Report verified counts and exceptions. Stop on an uncertain submission. Do not retry a charge or start outreach. Bulk chat runs and automatic completion notifications are unavailable. See the [setup and example](../guides/SKIP_TRACE_PROVIDERS.md#run-one-property-in-chat).
