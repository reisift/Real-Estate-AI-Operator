---
name: siftline
description: "List SiftLine boards and phases, and create or rename boards and phases. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 88.0% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0018055 → $0.000217448).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---

# SiftLine

Quinn's write skill for boards and phases. Shared `datasift_account` can read boards and preview; this tool can save. Board detail on the API does not include columns. Phases come from the board column list.

**Tool:** `siftline`. Reads run. Writes preview until `commit` true. Deletes need the confirm code from the preview, on a later turn.

Map: `reference/siftline.md`.

## Actions

| Ask | Action |
|---|---|
| What boards and phases exist | `boards`, `columns` (`board`) |
| Make a board or phase | `create-board` (`title`), `create-column` (`board`, `title`, plus any other value the account client accepts for `create-column`) |
| Rename | `rename-board` (`board`, `new_title`), `rename-column` (`board`, `column`, `new_title`) |
| Remove a phase | `delete-column` (`board`, `column`) |

Card moves stay on the shared account preview unless a later skill owns them. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live board or phase before saying a field cannot be stored.

## Writes

1. Preview. Say the board and phase titles. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. A delete: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the board and phase titles. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/siftline/scripts/siftline_boards.py boards`
