# How SiftFTM fits into SiftOS (AI Operator)

SiftFTM brings recent local filings into DataSift. A county collector can change when a courthouse changes its website without changing the team's marketing strategy. Once a verified record is in DataSift, its current facts determine which saved filters it matches.

**Today** · SiftFTM has county collectors, a run dashboard and Dropbox inbox routes. Source availability varies by county. Operator has no installed `clients/siftftm.py`. Settings can save proposed rules, but uploads do not execute those rules.

## Example · A new probate filing becomes eligible for review

1. The operator chooses the jurisdiction, list and intake schedule in the [first-to-market playbook](../../../playbooks/first-to-market.md). Atlas uses current Sold Properties, Market Finder and SiftMap evidence for market decisions. The county collector supplies filings.
2. A county script runs where it can access the source. It maps a filing to the shared columns and previews changes. Verify the exact property and account before committing. Street-only matching can be ambiguous. Start with [Add a county](ADD_COUNTY.md).
3. The authorized collector writes the record using the app's DataSift connection and reports the run. A run receipt or webhook tells Operator to verify the results. It does not prove that a particular record was added.
4. Quinn's existing **Records preset** can now find qualifying records. A **task preset** in SiftFTM Settings describes a possible task action. Selecting one never chooses a marketing audience. Research, skip tracing and outreach require their own playbooks and permissions.

## Developer handoff

Read [setup](SETUP.md) and [API.md](API.md). County scripts report via `POST /api/runs`. The browser reads `GET /api/runs`. For a configured Dropbox folder, the [optional inbox helper](skill/SKILL.md) demonstrates a one-time `POST /api/inbox/check`. Checking a folder does not start a courthouse scrape or approve an import.

A future Operator client should use the app URL and agent key for the protected inbox routes. Keep county credentials on the collector. Protect the dashboard and run routes before exposing real account data. Those routes currently do not require the agent key.

**First check** · Run `python -m unittest test_new_county -v` here. It exercises the local mapping and preview against a fake account. It does not access a courthouse or update a real record.
