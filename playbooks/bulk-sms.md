# Bulk SMS

**Planned and unassigned.** Reed currently supports research for practice and drafting in chat. The app-local client supports simulations only. No employee has a sending skill or live client. Until they are connected and tested, stop at the draft. Never claim a campaign launched.

Follow the [shared marketing workflow](README.md#marketing-across-apps). Use this playbook for outreach to existing DataSift records. Fresh county filings may use a different preset with the same tools. A reply in a current conversation is a separate action.

## Set up a strategy

1. Use the operator’s existing approved preset when supplied. Otherwise Atlas analyzes the market using Market Finder, Sold Properties and SiftMap. Include Doors to Deal when requested. Pass the recommended market, criteria and date range to Quinn. Ask when the audience is unclear.
2. Give Quinn's existing `records_filter_presets` tool the folder and preset definitions. Use `show`, `check`, `count` and `plan` to verify the account. Preview missing or changed definitions and obtain approval before saving. A saved preset grants no permission to send.
3. Start from the same eligible source criteria for both groups. Exclude restricted, opted-out, sold, not-interested and other ineligible records. Use only supported fields. Recheck any remaining exclusions before delivery.
   - **Needs a phone** adds `phone: 0`. Count these records before the ready-to-text filter. Quote any requested skip trace separately. Wait for spending approval, then read current matches again.
   - **Ready to text** adds `phone: 1` and, for a first touch, `sms_attempts: [0, 0]`. A phone field alone cannot establish that a number is eligible.
4. The playbook specifies the priority, maximum size, touch, messaging structure and stop rules. Reed’s assigned skill supplies the allowed wording, variables and handling of replies. If a required rule or template is missing, ask for it. Reed cannot invent the audience, offer, cadence or a new message structure.

## Run a batch

1. Read the saved preset in the right account. Verify the definition and fetch the required pages. Resolve eligible contacts through an authorized service. The account client's preset summaries omit phone numbers. Keep full contact details out of model prompts and logs.
2. Remove duplicates and contacts held by another job. Use one eligible property per owner and deduplicate shared phone numbers. Apply the playbook order and limit. Record the selected IDs and exclusion counts.
3. Reed follows the selected skill instructions and fills only permitted details. Show the audience, count, exact content or versioned template and substitutions, sending line, exclusions and cost. A person approves that batch. If the content or targeting rules change, prepare a fresh preview.
4. SiftSMS checks authorization, current eligibility and suppression at execution. Drop revoked targets without replacing them. A new match waits for the next run. Return a stable job ID. Confirm the provider’s actual state before reporting launch or delivery. If launch needs a person, report **Ready in provider**.
5. Link each callback to the original record and job. Never retry an unknown delivery blindly. Honor stops and human takeover immediately. Return facts to the team for authorized DataSift updates. Avoid duplicate notes. A confirmed attempt can move a record out of a first-touch preset once the underlying data changes.

## Handle one reply

Use the existing conversation and record. Reed follows the reply rules in his skill, asks for missing facts or hands off to a person. Preview that one reply separately. A new inbound message invalidates the pending draft. A reply cannot authorize a campaign. Use SiftPhone for human calls.
