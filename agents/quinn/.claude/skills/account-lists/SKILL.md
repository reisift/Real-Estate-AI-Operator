---
name: account-lists
description: "Create, rename, and list custom lists and list folders. System lists are read-only. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 87.9% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0020543 → $0.000248267).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---

# Account lists

Quinn's write skill for custom lists. Shared `datasift_account` can read and preview; this tool can save. Default Build already includes custom lists such as Tax Delinquent. County uploads land on those custom lists. A same-named system list is a different object, filled from SiftMap. If they asked for a custom list, use the custom list. Create a missing custom list even when a system list has the same name.

**Tool:** `account_lists`. Reads run. Writes preview until `commit` true. Deletes need the confirm code from the preview, on a later turn.

## Actions

| Ask | Action |
|---|---|
| What lists exist | `lists`, `system-lists`, `folders` |
| Make one list or folder | `create` (`title`, plus any other value the account client accepts for `create-list`), `create-folder` (`title`) |
| Make every missing custom list a filter needs | `ensure` with `titles` |
| Rename or remove | `rename` (`list`, `new_title`), `delete` (`list`) |

`ensure` looks at custom lists only. If the custom list is already there, leave it. If it is missing, preview creating it. A same-named system list does not count as the custom list. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live list before saying a field cannot be stored.

## Writes

1. Preview. Say the list titles. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. A delete: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the list titles. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/account-lists/scripts/account_lists.py lists`
