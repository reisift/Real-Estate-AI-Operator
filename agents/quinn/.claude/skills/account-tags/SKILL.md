---
name: account-tags
description: "Create, rename, and list property tags and tag folders so Records filters can use them. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 86.8% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0018549 → $0.000243939).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# Account tags

Quinn's write skill for property tags. Shared `datasift_account` can read and preview; this tool can save. Create a missing tag before a filter preset uses it.

**Tool:** `account_tags`. Reads run. Writes preview until `commit` true. Deletes need the confirm code from the preview, on a later turn.

## Actions

| Ask | Action |
|---|---|
| What tags exist | `tags` (`search`, `folder` optional), `folders`, `phone-tags` |
| Make one tag or folder | `create` (`title`, plus any other value the account client accepts for `create-tag`), `create-folder` (`title`) |
| Make every missing tag a filter needs | `ensure` with `titles` |
| Rename or remove | `rename` (`tag`, `new_title`), `delete` (`tag`) |
| Phone tag | `create-phone-tag` (`title`) |

`ensure` skips titles already on the account. Do Not Market and Returned Mail are already there on a Default Build account. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live tag before saying a field cannot be stored.

## Writes

1. Preview. Say the tag titles. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. A delete: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the tag titles. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/account-tags/scripts/account_tags.py tags`
