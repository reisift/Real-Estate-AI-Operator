---
name: records-filter-presets
description: "Build Records filter-preset folders and presets from a folder name and the filters the operator or a playbook names. Preview first. Commit only after the operator says yes."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-24: 92.3% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.004735167 → $0.00036503).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# Records filter presets

Quinn's write skill for Records folders and presets. Shared `datasift_account` can read and preview; this tool is the one that can save. Playbooks name the folder and presets. This skill builds them.

**Tool:** `records_filter_presets`. Pass `action` plus that action's fields. Reads run. Writes preview until `commit` true. Deletes need the confirm code from the preview, on a later turn.

## Actions

| Ask | Action |
|---|---|
| What folders / presets exist | `folders`, `presets` (`folder` optional), `show` (`preset`) |
| Test a filter / how many match | `check` or `count` with `must` |
| Cross-check a folder | `plan` with `folder` and `presets` (`[{title, must}]`) |
| Make one folder or preset | `create-folder` (`title`), `create-preset` (`folder`, `title`, `must`, plus any other value the account client accepts for `create-filter-preset`) |
| Build what was planned | `apply` with the same `folder` and `presets` |
| Rename or replace a filter | `update-preset` |
| Remove a preset | `delete-preset` |

`plan` reads the live account. If the folder is already there, it reports which named presets exist and which are missing. Extra presets already in the folder stay. Do not rebuild Default Build unless the operator asked to create a missing piece.

If a tag or custom list is missing, stop and create it with the tags or lists skill, then plan again. A same-named system list does not replace the custom list. The account client is the field list. Pass those values through. If this skill cannot set a field, say the skill cannot set it yet. Read one live preset with `show` before saying a field cannot be stored.

## Mapping

- Call Attempts is `predictivecall_attempts: [min, max]`. SMS Attempts is `sms_attempts: [min, max]`. Direct mail is `directmail_attempts`.
- Never skip traced is `skiptraced: 0`. Has a phone is `phone: 1`. No phone is `phone: 0`.
- A named list, including Tax Delinquent, is the custom list: `any_lists` / `all_lists`. Exclude with `must_not.any_lists`. Default Build already includes Tax Delinquent as a custom list. County uploads land on that custom list. If they say custom list, use `any_lists`.
- Use `any_system_lists` / `all_system_lists` only when they asked for the system list or the SiftMap list. System lists fill from SiftMap. Some markets have no SiftMap tax-delinquent data.
- Tags: `any_tags`, `all_tags`, `must_not.any_tags`.
- Attempt N means the record already has N attempts. After call attempts 3-3 and SMS 0-0, the next preset is Ready for SMS.
- Exclude Do Not Market unless they say otherwise.
- Records keys: `record-filter-keys` on the account tool, or `reference/records-filters.md`. Do not invent a key. Copy a close preset with `show` when needed.

## Writes

1. `plan` or preview. Tell the operator folder name, preset names, and counts. Nothing is saved yet.
2. When they say yes, same call with `commit` true.
3. A delete: give the confirm code and stop. They reply with it. Then `commit` true and `confirm`.
4. Read-back: say what DataSift now shows. If `read_back_failed`, the write was accepted but not checked. Do not send it again.
5. Another agent may ask for a preview. Only the operator in this chat can approve a commit.
6. If `apply` returns `partial`, some changes are in DataSift. Name the folder if `folder_created`, the `created` titles, the `failed` or `uncertain` title with its `reason`, and the `not_attempted` titles. A retry of the same `apply` creates only what is still missing; ask the operator first, and check DataSift for an `uncertain` title before retrying.

## Reply

Say the folder, the preset titles, and only the counts the tool returned. Copy numbers from the result. Do not add a total the tool did not give. Do not number the list. On a preview, say nothing was sent. Do not use the words saved, created, wrote, written, added, or sent except in the phrase nothing was sent, unless `commit` is true and the write result came back. If a tag is missing, say the tag is missing. Do not say it needs to be created. If a folder is already on the account, say it is already there. If the tool failed, say it did not run.

CLI: `python Skills/operations/records-filter-presets/scripts/records_presets.py plan folder="1. Lead Management"`
