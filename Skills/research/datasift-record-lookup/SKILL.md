---
name: datasift-record-lookup
description: >
  Look up a property record in the operator's DataSift (REISift) CRM account and
  return who owns it, how to reach them, where it sits in the pipeline, and what
  the team already knows. Read-only. Owned by Diggs. Use when someone says "pull
  the record for", "look up [address] in DataSift", "what do we have on",
  "check sift for", "who owns [address]", "any notes on", or gives an address
  and wants CRM context.
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# rules in reference/models.md
# A/B result 2026-12-04: 96% cheaper on the skill step than anthropic:claude-sonnet-4-6 (65% whole run).
# Savings table: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember
  fallback: anthropic:claude-sonnet-4-6
---

# DataSift Record Lookup (Diggs)

Find one property record in the operator's DataSift account and report back a
clean dossier. **Read-only — never write to DataSift from this skill.**

## Always check the developer portal

**Always reference https://developers.datasift.ai/ for fresh information.**
Endpoints and response shapes change. Any time a call errors or a field looks
missing, check the CRM spec:

- Docs: https://developers.datasift.ai/apis/datasift (Properties section)
- Raw spec: https://developers.datasift.ai/_bundle/apis/datasift.json?download

If the portal disagrees with `clients/datasift_account.py` or this file, the portal
wins. Report the mismatch in your reply so the operator can get the client fixed.
Shared rules: `reference/datasift-api.md`.

## Required secret

| Env var | Where |
|---------|-------|
| `DATASIFT_API_KEY` | Fly secret or local `.env` — the team-wide DataSift key |

Never print, echo, or paste the key.

## Inputs

- **Address** (street line is enough, e.g. `606 W Yukon St`), **or**
- **CRM UUID** if it's already in the conversation.

No address and no UUID → ask the operator. Don't guess.

## Run it

**In Discord:** call the `datasift_record_lookup` tool with `address` or `uuid`.
It returns the JSON dossier below plus an `exit_code`.

**Locally (testing):** from `agents/diggs`:

```bash
python .claude/skills/datasift-record-lookup/scripts/lookup.py "606 W Yukon St, Tampa, FL"
python .claude/skills/datasift-record-lookup/scripts/lookup.py --uuid <crm-uuid>
```

Options: `--messages N` (default 20), `--activity N` (default 25), `--raw` (full CRM record).

Exit codes:

| Code | Meaning | What you do |
|------|---------|-------------|
| 0 | Record found | Summarize (format below) |
| 3 | No CRM match | Say so; ask for the exact address as it appears in DataSift, or the UUID |
| 2 | Auth problem | Stop. Tell the operator the DataSift key is missing or invalid. Don't retry. |
| 1 | API error | Report what failed and point to the portal |

## How the lookup works

1. **Autocomplete first** — the same address lookup the Records page uses (`GET /api/internal/property/autocomplete/?address=`). It returns only properties already in the account, with their `uuid`. It's a literal prefix match on the stored address, so it tries in order: the full address as typed, the full address abbreviated (`Road`→`Rd`, `North`→`N`, `Florida`→`FL`), the street line, the street line abbreviated, then house number + street name without the suffix. If autocomplete itself errors, it falls back to the property search (`POST /api/internal/property/` + `x-http-method-override: GET`).
2. Multiple matches → picks the one with a non-null `status` (actively managed lead). The rest come back in `other_matches`. **Always mention duplicates.**
3. Pulls the full record **by uuid**, then message board, custom fields (select values resolved to labels), pipeline cards, open tasks, and recent activity.
4. Any secondary pull that fails is listed under `errors` — the rest of the dossier still comes back. Mention every error in your reply.

## Reply format

Keep it short in chat (Discord caps a message at 2000 characters). Lead with routing info:

```
DataSift record: <address>  (uuid <uuid>)
Status: <status> · Assigned: <name or unassigned> · Pipeline: <board → column>
Owner: <name> (<person/company>, age <n>, deceased <y/n>) · Mailing: <if different>
Phones: <count>, best: <number as given, like "ending 0100"> (<type>, <status>, tags) · Contact made: <y/n> · DNC: <y/n>
Last contact: <date> <event> · Open tasks: <n>
Tags: <top tags> · Lists: <lists>
Distress: <tax delinquent / foreclosure / probate / liens — only what's populated>
Notes: <motivation, title flags, callback window from insights; 1–2 key message-board lines>
Flags: <duplicates, errors, unassigned, no contact in 30+ days>
```

## Rules

- **Read-only.** No tags, status changes, messages, or tasks.
- **Don't invent fields.** Missing in the dossier → say "not in DataSift".
- **Use `insights`.** Motivation, title flags, and callback window are already extracted from the message board.
- **DNC / opt-out owners.** Flag them clearly so nobody dials them.
- **Phone numbers stay in DataSift.** They reach you masked to the last four digits ("ending 0100"). Never print, guess, or ask for a full number: the operator dials from DataSift.
