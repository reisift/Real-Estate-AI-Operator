---
name: sequences
description: "List sequences and create a sequence from a trigger, conditions, and actions. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 90.4% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0031708 → $0.000303597).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# Sequences

Quinn's write skill for sequences. Shared `datasift_account` can read and preview; this tool can save. Sequences are not in the published OpenAPI spec. The Open API key can still list and create them.

**Tool:** `sequences`. Reads run. Writes preview until `commit` true. Deletes need the confirm code from the preview, on a later turn.

Map: `reference/sequences.md`. Call `catalog` before inventing a payload. Copy a live sequence with `show` when the operator wants one like Default Build.

## Actions

| Ask | Action |
|---|---|
| What exists | `folders`, `sequences` (`folder` optional), `show` (`sequence`), `catalog` |
| Make a folder or sequence | `create-folder` (`title`), `create` (`title`, `trigger`, `folder`, plus any other value the account client accepts for `create-sequence`) |
| Change, on/off, remove | `update`, `turn-on`, `turn-off`, `delete` |

`create` resolves board, column, task preset, tag, and list titles to uuids. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live sequence with `show` before saying a field cannot be stored.

Live triggers on this account: `card.moved`, `task.completed`, `property.status.updated`, `property.tags.added`.

Live actions: `create-task-by-preset`, `property-tasks-delete-all`, `set-field-value`, `create-siftline-card`, `move-siftline-card`, `delete-siftline-cards`.

## Writes

1. Preview. Say the sequence title, trigger, and folder. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. A delete: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the sequence titles. Quote trigger and action names exactly as the tool returned them. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/sequences/scripts/account_sequences.py sequences`
