---
name: task-presets
description: "Create, update, and list task preset groups and task presets. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 91.1% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0018112 → $0.000160544).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---

# Task presets

Quinn's write skill for task preset groups and task presets. A group is the folder. Shared `datasift_account` can read and preview; this tool can save.

**Tool:** `task_presets`. Reads run. Writes preview until `commit` true. Deletes need the confirm code from the preview, on a later turn.

## Actions

| Ask | Action |
|---|---|
| What groups / presets exist | `groups`, `presets` (`group` optional), `show` (`preset`) |
| Make a group or preset | `create-group` (`title`), `create-preset` (`title`, `group`, plus any other value the account client accepts for `create-task-preset`) |
| Change or remove | `update-preset`, `delete-preset`, `rename-group`, `delete-group` |

The account client is the field list. Pass those values through. Do not keep a second list here. If `order` is omitted, the client uses the current count in that group. Read one live preset with `show` before saying a field cannot be stored.

Putting a task on a record is a different job. This skill only builds the presets.

## Writes

1. Preview. Say the group and preset titles. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. A delete: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the group and preset titles. Do not number the list. Do not add a count the tool did not give. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/task-presets/scripts/task_presets.py presets`
