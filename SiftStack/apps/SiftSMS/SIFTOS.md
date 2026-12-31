# How SiftSMS fits into SiftOS (AI Operator)

SiftSMS gives a team one place to track a text campaign from a reviewed audience to individual replies. SiftOS decides which records qualify and what the team is allowed to say. SiftSMS tracks what happened to each message.

**Today** · The web dashboard and FastAPI service use synthetic campaigns. You can inspect a batch and simulate outcomes. No SMS provider is connected. Reed has no live sending tool.

## Example · Text up to 500 Knoxville owners each weekday

1. The operator confirms the market, cap, frequency and follow-up rules in the [SMS playbook](../../../playbooks/bulk-sms.md). If market analysis is needed, Atlas uses current market data and passes the criteria to Quinn.
2. Quinn creates or verifies a named DataSift Records preset such as **Marketing — SMS / Ready to Text**. Records appear as their facts match the criteria. Diggs handles separately authorized contact research.
3. At the scheduled time Operator rechecks exclusions, deduplicates owners and numbers, and selects up to 500 by the agreed priority. Reed fills the permitted message structure from the assigned skill. Show the exact audience, sending line, copy, substitutions and cost for review.
4. The app receives a fixed batch. If an owner opts out before submission, drop that contact. Never substitute a new match. Return the job ID and per-contact outcomes to Operator. An approved record update can change which preset a seller matches next.

## Developer handoff

Use [setup](START_HERE.md) and the [API contract](API.md). The [local client](clients/siftsms.py) provides `preview` and `status`. Operator would use `clients/siftsms.py` through a reviewed skill. It needs the app URL and API key. The reviewer credential stays outside the agent.

The caller supplies a stable job UUID, account, preset, touch, sender and recipients with record, owner, demo contact and final message. A changed batch needs a new preview. Submission, delivery and reply are separate states. A simulated submission proves no delivery.

**First check** · In the demo dashboard, open the example batch twice. You should see the same job. Browse another preset and verify the batch stays unchanged. Run `python -m unittest test_api -v` to exercise suppression and duplicate submission.

Before a real campaign, add durable deduplication, verified batch approval, a provider adapter and authenticated reply handling. Operator must reconcile any uncertain outcome before retrying or updating DataSift.
