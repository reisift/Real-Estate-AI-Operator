---
name: custom-fields
description: "Create custom field groups and fields, including field types and select options. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 86.5% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.0031128 → $0.000421215).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# Custom fields

Quinn's write skill for field groups and field definitions. Shared `datasift_account` can read and preview; this tool can save.

**Tool:** `custom_fields`. Reads run. Writes preview until `commit` true.

Map: `reference/custom-fields.md`.

## Field types

`text` multi-line · `text_input` single line · `url` · `boolean` · `number` · `phone` · `money` · `date` · `select` · `multiselect`.

`select` and `multiselect` need `options`. `entity_type` is `property`.

## Actions

| Ask | Action |
|---|---|
| What groups or fields exist | `groups`, `fields` (`group` optional), `types` |
| Make a group | `create-group` (`title`) |
| Make a field | `create-field` (`label`, `field_type`, `group`, optional `options`, `placeholder`, `required`, `position`) |
| Change | `update-group`, `update-field`, `add-option` (`field`, `option`) |

Deleting a definition is not in this skill. The published guide says that is app-only.

## Writes

1. Preview. Say the group, field, type, and options. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Say the group and field names. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back.

CLI: `python Skills/operations/custom-fields/scripts/custom_fields.py groups`
