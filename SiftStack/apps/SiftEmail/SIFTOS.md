# How SiftEmail fits into SiftOS (AI Operator)

SiftEmail gives the team a campaign view for a selected group of owners. It keeps subject lines, message previews and outcomes tied to the right DataSift records. An individual follow-up in an existing conversation stays with the operator's normal email workflow.

**Today** · The dashboard and FastAPI service simulate campaigns using demo contacts. There is no live email delivery or automatic CRM writeback. The app-local client has no employee assignment.

## Example · Email owners in a saved market segment

1. The operator chooses the [email playbook](../../../playbooks/email.md), sending identity, message rules and frequency. Atlas can recommend a market. Quinn checks or creates the Records preset using the existing preset skill.
2. The agent reads current matches, verifies exclusions and chooses one eligible address per owner. If research is missing, Operator can ask Diggs for a separate authorized task. SiftEmail never calls SiftDeep or runs a prospecting skill.
3. Reed follows the approved copy structure and prepares the exact subject and body for each recipient. The operator reviews the audience, sender, content and cost. Newly matching records wait for the next batch.
4. SiftEmail reports the batch and per-contact outcomes. Operator checks the record and account before an authorized update. A reply alone cannot start another campaign, text or call.

## Developer handoff

Follow [setup](START_HERE.md) and [API.md](API.md). The [local Python client](clients/siftemail.py) can preview and inspect a job. The intended integration is a reviewed skill calling Operator's own `clients/siftemail.py` over HTTP. Keep provider and review credentials on their respective services.

The preview takes a stable job UUID, account, preset, touch, sender and recipients. Each recipient has a record ID, owner, demo contact, subject and message. The app returns a revision and per-contact statuses. A separate reviewer can simulate submission of that exact revision. Status changes distinguish submission, delivery, replies, suppression and failure.

**First check** · Open the demo batch, inspect its subjects and messages, then preview the next page of Records presets. The batch should stay unchanged. Run `python -m unittest test_api -v` to verify account checks, cancellation and retries.

Before a real send, implement provider validation, persistent receipts and suppression, verified approvals and authenticated delivery events. An uncertain provider outcome requires reconciliation before another attempt.
