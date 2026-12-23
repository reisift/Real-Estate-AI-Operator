---
name: siftmap-filter-presets
description: "Save, update, and search SiftMap filter presets. Preview first. Auto-add spends usage and needs a confirm code. There is no SiftMap CSV download route."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-22: 91.4% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.002672667 → $0.000230848).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:xiaomi/mimo-v2.6-pro
  fallback: anthropic:claude-sonnet-5-5
---

# SiftMap filter presets

Quinn's write skill for saved SiftMap filters. Records presets are a different skill. Shared `datasift_account` can list and preview; this tool can save. The published API has no SiftMap filter folders. Save named filters.

**Tool:** `siftmap_filter_presets`. Reads run. Writes preview until `commit` true. Delete and `auto_add` need the confirm code from the preview, on a later turn.

## Actions

| Ask | Action |
|---|---|
| What SiftMap filters are saved | `list`, `show` (`filter_id` or name) |
| Which keys exist | `keys` |
| What a filter matches now | `search` with `filters` / `addresses` / `filter_data` |
| Save a filter | `create` with `name`, `filter_data`, plus any other value the account client accepts for `create-map-filter` |
| Change or remove | `update`, `delete` |

`filter_data` is `{addresses, filters}`. SiftMap keys are not Records keys. Read `keys` before building. Unknown keys are ignored and the search widens.

`auto_add` keeps adding matches and spending property usage. It needs `limit` and `limit_type` (`hourly`, `daily`, `weekly`, `monthly`). Leave auto-add off unless they asked for it. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live saved filter with `show` before saying a field cannot be stored.

## Download

`search` returns SiftMap rows (basic facts, free). That is the download this API has. There is no published SiftMap CSV export. Adding matches into the account is a separate spend, not this skill.

## Writes

1. Preview. Say the name, the location, and the filters. Nothing is saved yet.
2. When the operator says yes, same call with `commit` true.
3. Delete or auto-add: give the confirm code and stop.
4. Another agent may ask for a preview. Only the operator in this chat can approve a commit.

## Reply

Name the filter and only the count or rows the tool returned. On a preview, say nothing was sent. Do not say saved, created, wrote, or added unless `commit` is true and the write result came back.

CLI: `python Skills/operations/siftmap-filter-presets/scripts/siftmap_presets.py list`
