# Set up the skip-trace providers

Read [Multi Skip Trace and Score](../playbooks/multi-skip-trace-and-score.md) first. These are independent providers. Set up only the ones you intend to use. No provider is required to start the team. Keep each company's keys in its own private environment or secrets manager. Never paste keys into chat or put them in templates, logs or export files.

## Before starting

Use the project virtual environment and install the base packages with `python -m pip install -r requirements.txt`. Keep the keys for the providers you select in your private environment. Copy the setting names from `.env.example`. Do not paste keys in a chat, commit them or include them in the access email. For a hosted worker, configure the same settings in that service's secrets and confirm its outbound IP. Standalone previews read process settings only. If your local secrets are in `.env`, install the optional CLI with `python -m pip install -c constraints.txt "python-dotenv[cli]"`, then use `python -m dotenv -f .env run -- python scripts/preview_skip_trace.py datasift "Pilot"` with an exact one-property Records preset. Never place a secret directly in a command.

| Step | Access and required input | Check before a paid run |
|---|---|---|
| DataSift | `DATASIFT_API_KEY`, Records access, source list and preset, permission to trace and update the selected owner | Check the exact group, add-on and price. Paid native tracing stays disabled in this draft. |
| SmartSkip | DataSift for Records plus `SMARTSKIP_KEY`, API-enabled account and wallet, name and property address | Confirm API access and rates, then preview `smartskip` against the same pilot. |
| DirectSkip | DataSift for Records plus `DIRECTSKIP_API_KEY`, approved outbound IP, billing card, name and both addresses | [Request access](#directskip-access-email), then preview `directskip`. An accepted preset does not confirm the provider key. |
| TrestleIQ | `TRESTLE_API_KEY`, Phone Intelligence with activity scores and line types, authorized US phone numbers | Price the unique set. DataSift access is also needed for saving results. |

Run `python scripts/plan_multi_skip.py` to inspect assignments without contacting a provider. A missing or disabled assignment cannot run from chat. The independent previews check Records selection only. For scoring, use the private worker's `number_score.preview` with the verified per-number rate. Test a single owner end to end before allowing a batch.

## Run one property in chat

The starter team includes all four skills on Diggs. For an existing team, install the skills you need with the normal [skill installer](HOW_TO_ADD_A_SKILL.md), retain DataSift account access and allow writes on the selected skills. Assign `multi-skip-trace-and-score` under `playbooks` in the same agent's settings.

1. Configure `SKIP_TRACE_OPERATORS` with the authorized Discord or Slack user IDs, separated by commas. Use a private channel. Empty disables these tools. Use the same private settings on the team process and worker. Restart after changing settings.
2. Enter the verified decimal USD rate for each paid provider you use. For example, if your provider confirms 15 cents, enter `0.15` for `SMARTSKIP_USD_PER_SEARCH` or `DIRECTSKIP_USD_PER_SEARCH`. If scoring costs 1.5 cents per phone, enter `0.015` for `TRESTLE_USD_PER_PHONE`. These estimates cannot enforce provider billing. Never assume the example prices.
3. Connect DataSift and choose a list-based Records preset. Use a single eligible property or supply its exact property UUID. The record must have a blank status, one unambiguous owner and no marketing suppression. Confirm that you have permission to send the named information to each service. Enable only the providers you need.
4. In the agent’s text channel try “Diggs, preview DataSift skip tracing for my one-property Records preset Pilot.” Check the target and expected charge. Reply using the exact confirmation code shown if you want to submit it. For a standalone external search, substitute SmartSkip or DirectSkip. For existing phones, ask for TrestleIQ scoring only.
5. Ask “Diggs, check the DataSift trace status for Pilot.” Keep the same operator, channel, thread, preset spelling and property UUID throughout. The worker checks delayed results. It does not post an unsolicited update. A ready native result needs a separate save approval for its source labels. Request the next provider only after that.
6. Ask “Diggs, preview saving the results for Pilot.” For multiple sources, do this once at the end with the last external tool, after any requested scoring. The preview shows counts, source and effects. The full private note stays out of chat. Approve only the displayed step. Inspect Records afterward. A saved external run is closed. One approval never authorizes a whole preset.

### Storage and recovery

Use database mode for a real run. In local memory mode, stopping the gateway loses pending receipts and duplicate protection. Never restart an uncertain order on the strength of an empty queue. Check the provider and Records first. The dispatcher checks pending work and processes approved scoring one phone at a time. A worker crash, changed assignment, key, owner or uncertain result may require manual reconciliation. Do not use a new thread to retry. The order guard permits one submission per account, property, owner and provider. Repeating a provider requires manual reconciliation.

The private job temporarily contains owner results and phones in the team's state store. Restrict database access accordingly. Saving the final external result clears the raw data from that job. With the worker running and configured, unfinished jobs are compacted after 24 hours. An order receipt, counts and duplicate guards can remain. This does not erase provider records or backups. No bulk chat submission or automatic outreach is enabled.

### Optional relationship labels

Install `python -m pip install -r requirements-skip-trace.txt` in the worker environment to use the same offline first-name hints as the original workflow. Without the package or when a name is ambiguous, use Child, Sibling, Parent or Spouse. The name lookup refines an existing relationship only. It cannot establish kinship. Review inferred labels before approving. Unknown relatives remain Relative.

## DataSift

Use the existing DATASIFT_API_KEY. Check credits, native tracing features and any automatic skip tracing already included in your plan. Start with a dedicated Records preset containing exactly one eligible prospect in an account with other records. Inspect that record before using the preview.

```powershell
python Skills/research/datasift-skip-trace/scripts/native_trace.py "Pilot"
```

This uses the shared DataSift client and expects the key in the process environment. The CLI cannot submit. A dry-run count alone is insufficient evidence of cost or identity. The earlier SiftStack utility records an account-wide incident with a top-level properties array. Never send that shape. The new pilot uses a nonempty list-scoped query, dry_run and expected_count. A query might still change between checks. Verify the behavior with the DataSift team or in an isolated test account before activation. Keep paid and bulk submission off until scope and price protection are verified.

Read [DataSift properties](https://developers.datasift.ai/guides/properties#skip-tracing) and [activity reporting](https://developers.datasift.ai/guides/activity-and-reporting). Verify the job and owner phones by exact ID. A pending job is not a no-hit.

### Independent preset pilots

The private skill entry points are `native_trace.run`, `smart_trace.run` and `direct_trace.run`. They each take an exact list-scoped Records preset. No earlier provider is required. Start with a dedicated one-property preset with a named owner, blank status, no suppression and no previous completion for that source. If a preset contains more than the limit, refine the preset. The limit never selects the first rows. Unrecognized or changed criteria and unresolved identity stop the run.

Use `python scripts/preview_skip_trace.py smartskip "Pilot"` or substitute `directskip` or `datasift`. For one exact property inside a larger saved preset, add `--pilot-property <property-uuid>` with the default limit of one. This keeps the saved criteria, adds the ID inside `query.must`, and rejects an empty, different or wider result. It does not edit the preset. Use a private process configured with DATASIFT_API_KEY. No .env is loaded. This reads DataSift and can request its native dry run. It never calls external providers, submits a paid search or changes Records.

For either external skill, the private worker passes the verified maximum rate as `unit_cents` and keeps the preview's `run_id`. An absent rate blocks submission. This is an operator-supplied estimate, not a provider-enforced cap. Confirm current rates, account, exact selection and disclosure before sending any record. Use the same arguments on approval, with the reserved `approved_plan` digest and a durable atomic `claim_once` callback. Persist the receipt before polling. The standalone preview command cannot grant approval. The deployment still needs private worker and chat integration.

### Native tagging pilot

The [raw DataSift schema](https://developers.datasift.ai/_bundle/apis/datasift.json?download) gives the skip-trace endpoint a `tags` array. It does not establish when tags appear or identify the phones returned. For the pilot keep that field out of submission. Use the activity feed filtered by `type=skip_trace`. Verify a matching completed single-record job and exact results. Check the real receipt ID and returned phone evidence during the pilot. DataSift uses `complete` in the activity feed. Require all rows processed and reconcile the activity’s final cost, no-result count and results before recording success. An exact-ID pilot on an included plan requires explicit acceptance, a matching dry-run count, the active subscribed add-on, plan inclusion and the free-tracing feature. Do not infer that other accounts are covered. If missing, pause for manual reconciliation. No background polling is installed.

The account, owner and property variants of `add-phone-tag/` accept arrays. The pilot sends one array per property to `POST /api/internal/property/{uuid}/add-phone-tag/`. Each entry supplies only `number` and `tags`. After verifying phone tags, add the property tag with `POST /api/internal/property/{uuid}/add-tags/` if missing. Use the client's verification reads. Never resend an entire owner list. Keep a CSV upload as an optional manual alternative. No default account-wide phone match.

## SmartSkip beta

1. Confirm access with the [API access guide](https://docs.smartskip.io/guides/premium-access). Create a private key in the profile's API Keys area. Set SMARTSKIP_KEY. Do not use the old app password, session cookies or browser automation.
2. Verify access with GET /v1/status. Check the [wallet and current rates](https://docs.smartskip.io/guides/wallet-and-billing). Submission reserves funds. Matched searches charge the wallet. Failed and no-match searches release the hold.
3. Use the [v1 contract](https://docs.smartskip.io/openapi.json) at https://api.smartskip.io with bearer authentication. The client uses address, city, two-letter state, ZIP as text and optional name components. Use a unique opaque client_reference per subject within each batch.
4. Persist a separate Idempotency-Key with the exact request before POST /v1/searches or POST /v1/batches. Use the same key and identical payload after an uncertain submission. Changing the key may charge twice. A new search after a confirmed failure is a new approval decision.
5. Save the returned IDs. Check GET /v1/searches/{id} or GET /v1/batches/{id} about every five seconds. Keep an account-wide throttle across workers. Respect Retry-After on 429. Stop for authentication, billing, scope or payload errors. Use at most 100 subjects per batch and read every page, up to 25 per page. Reconcile the original reference and returned search ID. Deleted results require review.

[Search states](https://docs.smartskip.io/guides/searches) · [Batch pages](https://docs.smartskip.io/guides/batches) · [Retry rules](https://docs.smartskip.io/guides/idempotency) · [Rate limits](https://docs.smartskip.io/guides/rate-limits)

Single searches return a `srch_` receipt. Read matched contacts from `data.results`. A batch returns a `bat_` receipt with `rec_` IDs for individual rows. Poll with `smart_trace.check_run`. Match every record ID and client reference against the receipt. Read contacts from `data.records[].result.results` and keep owner phones, possible relatives and excluded associates separate. Account access can limit responses to counts. Batch completion alone never proves a match. The public API uses JSON for both paths. No CSV switch is documented.

Beta availability and response fields can change. Check the live schema before the pilot. If access is unavailable, use a reviewed export manually. Never silently switch to a browser login or order a second search.

## DirectSkip

1. Identify the public outbound IP of the machine that will actually run the worker. For hosted execution, arrange stable egress first. Do not assume a laptop IP covers the deployment.
2. Email support@directskip.com with subject **Request API Key**. Provide the email registered to your account and the public outbound IP. Ask them to enable API access for that address.
3. In the [DirectSkip portal](https://app.directskip.com), open **Your Profile → API Access**. Once issued, store the key as DIRECTSKIP_API_KEY. Under Credit Card, update or add a card, return to the profile, select the card and save. Confirm current billing terms and rate.
4. Use POST https://api0.directskip.com/v2/search_contact.php with JSON and normal TLS verification. The v2 request puts api_key in the body. Supply first and last name, both full addresses, and custom_field_1 for the subject reference. Check input.custom_field1 on return. Inspect status.error even for HTTP 200. Ask a human about any billing error or uncertain submission. No automatic retries.

The supplied v2 guide describes one JSON search per request. Read `contacts[].phones[].phonenumber` and `contacts[].relatives[].phones[].phonenumber`. Preserve the source with each candidate. There is no documented switch to CSV for a large preset. For multiple subjects supply a durable private `save_result` callback. Stop at an ambiguous result or exception. Empty contacts with an empty result code are unresolved until the provider confirms their meaning. Check the saved responses before continuing.

A confirmed CI response must still match the subject. Hold AB2 and unknown result codes. No relationship or mailing address can be assumed for a DirectSkip-only relative. The provider's customer setup PDF is the reference for access.

### DirectSkip access email

Send this from the account holder's email after replacing both placeholders. Use the public IP that DirectSkip will see for the worker. If you run locally and in the cloud, ask whether both addresses can be approved. Leave out passwords, API keys, payment details and property records.

**To**  support@directskip.com

**Subject**  Request API Key

> Hi DirectSkip team,
>
> I'd like to enable API access for my DirectSkip account so I can run contact searches from my AI Operator setup.
>
> My registered account email is [account email]. The computer or server that will send the requests uses [public outbound IP].
>
> Could you enable API access, allow that IP and let me know where to retrieve my key? Please also confirm the current price per search or match, how no-results are billed and whether I need to finish any billing setup.
>
> Thanks,

> [Your name]

After approval, follow steps 3 and 4 above. If the IP changes, update the allowlist before trying a new request. A transport or billing error does not establish that an order failed. Check the prior request first.

## TrestleIQ

Configure TRESTLE_API_KEY for Phone Intelligence. Confirm the plan covers activity_score and line_type before ordering. Use GET https://api.trestleiq.com/3.0/phone_intel with x-api-key and a normalized phone. No paid add-ons by default. Keep URLs containing phones out of logs. Dedupe within one account and run. Stop on credit or authentication errors. Do not mark failed or missing scores as Drop.

## Shared source tagging

Each tracing script exposes a private `tag_results` step. For the SmartSkip and DirectSkip pilot, pass the original stored scope (account, property UUID, owner UUID, provider, activity set to the unique subject reference, subjects set to 1), reconciled result and verified selection (matching trace_scope, outcome and retained numbers). Select only eligible numbers found in that source response. Review relatives, exclusions and scoring first. Existing phones get additive tags. For new numbers the reviewer must explicitly include `allow_new=True` in the private selection before previewing the exact write plan. Upsert only new numbers with their provider tag. Require a full owner phone count and stay within the 30-phone limit. Re-read before marking the property. Never replace a whole phone list. A missing, stale or incomplete readback holds the job. Multiple subjects per property, automatic scoring decisions, background jobs and chat approvals still require integration. Never infer a no-hit from missing phone details. Consult the [4 W’s](../brain/datasift/account-actions.md) before adding another provider.

### Waiting for native completion

A submission may return cost, number of records, cost per owner and balance without an activity ID. A private worker must save its claim before submitting once. For a count receipt keep the returned `monitor` object privately. Call `trace_monitor.poll_native` for one read-only check. If pending, persist `next_check` and release the worker. The polling intervals are 15 seconds for two minutes, one minute through minute 15, then five minutes. After 24 hours of waiting, stop for manual reconciliation. Never resubmit on timeout. The dispatcher runs these checks for submitted chat jobs. The preview CLI does not start a worker.

Match the activity’s type, creation window, total, processed count, final cost and completion status. Each selected property log must show `owner.sent.skiptrace` on the selected owner with `payload.attrs.activity` equal to that exact activity UUID. Use only the event’s `phones` values verified on the owner. An activity feed alone, a shrinking preset or the owner’s current phone list cannot prove ownership of results. Multiple candidate activities, incomplete logs or differing owners require reconciliation. For concurrent jobs, use the receipt ID where available. A claim without a valid receipt needs manual reconciliation.

### Private relative review

SmartSkip single searches return a receipt, then JSON. Keep each relative’s name, relationship, phone entries and address object together. Display unavailable addresses as missing. Address observations include first and last seen dates when supplied and do not prove deliverability. Exclude associates. DirectSkip v2 returns JSON per request. Its observed relatives had a name, age and phones. Never assign a subject’s confirmed address to a relative. A shared number can occur under several names. Deduplicate the number for scoring and preserve each reported association separately. Provider matches do not verify kinship.

When a source flags a number disconnected, hold it for review even if another occurrence has no flag. Keep source history for numbers already present. A high score alone does not settle a conflict. Pass held numbers to `number_score.tag_preview` and omit the scored property tag while unresolved. Keep the original provider line type privately. The Records type mapping groups fixed and non-fixed VoIP and toll-free lines under landline, following the existing workflow. No new messaging, consent or verified phone status follows from a score.

### Standalone and combined writeback

For a single provider call `smart_trace.finish_record(item, day)` or `direct_trace.finish_record(item, day)` with its reconciled item. For a joint run collect both items first and call `plan_multi_skip.finish_record(items, day)` once per property. Use the original trace date in YYYY-MM-DD format on every retry. Supply verified scores and any held numbers. Review the private preview before reserving its exact write plans. A durable, single-use claim is required for commit. The low-level `tag_results` helper alone does not create a board note.

Each standalone note names its own source. The combined heading is SmartSkip + DirectSkip. Use one subject line, then group relatives by the traced person. Show phone endings and reported addresses beneath each name. Preserve a person without phones, omit missing addresses, and keep names, scores and line types off relationship tags. When the same number is shared, attach all applicable roles. A standalone DirectSkip search generally supplies no relationship. Use Relative unless supported by a matched source. Do not infer a family role from a name alone.

Combine numbers before writing. At the 30-phone limit, save Dial First, Second, Third, Fourth, then Drop. Within a tier favor the subject's own number, then numbers both providers found. Unknown scores on new candidates block an over-cap write. Existing phones stay intact. Show stronger candidates that would require replacing one for separate review. Never submit more than will fit. The owner cap applies to the complete owner inventory, even when a preset shows just one property.

## Diggs owns the playbook and its skills

The playbook is loaded from the Diggs configuration for guidance. Its YAML example is the ordered list used by the offline planner. Check which skills are installed and enabled without calling providers.

~~~powershell
python scripts/plan_multi_skip.py
python scripts/plan_multi_skip.py --sources datasift-skip-trace directskip-skip-trace
python scripts/plan_multi_skip.py --score-only
~~~

The default installation target for all four skills is Diggs. Customize the source list before installing. Add a tracing provider as its own skill and client. Keep provider-specific rules in that skill. Map completion tags to the chosen sequence. Review how the provider measures cost and what counts as a successful zero result.

Install each selected skill through the normal installer only after its adapter, tests and model routing are approved. Check that the validator belongs to the same employee. Keep the agent's existing record lookup. Do not hand paid requests to a read-only delegate.

## Engineering checks

Run `python scripts/test_multi_skip.py` and `python scripts/test_trace_chat.py` offline. The clients do not read service credentials at import. Synthetic responses prove local behavior only. Before release, review the adapters, approval and retry paths, run the required model benchmarks with permission, regenerate manifests and test the installed copies. No provider result or record ID belongs in a public fixture.
