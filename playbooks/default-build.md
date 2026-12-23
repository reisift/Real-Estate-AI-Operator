# Default Build (Quinn)

Cross-check the Lead Management Default Build. **Not an employee.** Quinn runs this playbook with the Records filter-preset skill. Do not rebuild a folder that is already intact.

New accounts already have this folder. On an existing account, report what is there.

## Folder

`1. Lead Management`

Pass these presets to `plan` / `apply`:

```json
[
  {"title": "0. Call New Lead Tasks", "must": {"tasks": [{"title": "Call New Lead", "status": {"status": "overdue"}, "is_completed": false}]}},
  {"title": "1. Unqualified Lead Tasks", "must": {"any_property_status": ["No Contact New Lead"], "tasks": [{"status": {"status": "overdue"}, "is_completed": false}]}},
  {"title": "2. Qualified Lead Tasks", "must": {"any_property_status": ["Cold Lead", "Warm Lead", "Hot Lead"], "tasks": [{"status": {"status": "overdue"}, "is_completed": false}]}},
  {"title": "3. Leads Missing Tasks", "must": {"tasks_incomplete": [0, 0], "any_property_status": ["new_lead", "No Contact New Lead", "Cold Lead", "Warm Lead", "Hot Lead"]}},
  {"title": "4. Send Back to LM Tasks", "must": {"tasks": [{"title": "Send Back to LM", "status": {"status": "overdue"}, "is_completed": false}]}}
]
```

## Order

1. `records_filter_presets` `plan` with folder `1. Lead Management` and the five presets above.
2. If the folder and presets are already there, say Default Build is intact. Stop.
3. If a piece is missing, show the operator. After they say yes, `apply` only the missing pieces.
4. Task presets, boards, phases, statuses, custom fields, and sequences that belong to Default Build are checked with `task_presets`, `siftline`, `account_statuses`, `custom_fields`, and `sequences`. Missing pieces preview first. Commit only after the operator says yes.

SiftMap saved filters are a different skill. This playbook does not create Dream 100 or Daily Sprint.
