---
name: account-statuses
description: "Create property statuses and turn them on or off. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 85.7% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0016818 → $0.000241227).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# Account statuses

Quinn's write skill for the property status dropdown. Shared `datasift_account` `statuses` reads global buckets. This tool reads `property-statuses` and can save.

**Tool:** `account_statuses`. Reads run. Writes preview until `commit` true. Turn-off and delete need the confirm code from the preview, on a later turn.

Map: `reference/statuses.md`.

Turning a status off removes it from every property that has it. Move those records first.

## Actions

| Ask | Action |
|---|---|
| What statuses exist | `statuses`, `global-statuses` |
| Make a status | `create` (`title`, plus any other value the account client accepts for `create-status`) |
| Rename or recolor | `rename` (`status`, `new_title`, plus any other value the account client accepts for `update-status`) |
| On or off | `turn-on` (`status`), `turn-off` (`status`) |
| Remove | `delete` (`status`) |

Setting a record to a status is a different job. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live status before saying a field cannot be stored.

## Writes

1. Preview. Say the status title. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. Turn-off or delete: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the status titles. Say whether each is on or off when the tool returned `is_active`. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/account-statuses/scripts/account_statuses.py statuses`
