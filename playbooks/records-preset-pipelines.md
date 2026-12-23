# Records preset pipelines (Quinn)

Playbooks name the folder and presets. Quinn's skills build them. Update the playbook when the pipeline changes. Do not bake a strategy into the skill.

Whoever runs the playbook hands Quinn the folder, presets, tags, and lists. Quinn creates missing tags and custom lists first, then the folder and presets.

## Order

1. Read the live folder with `records_filter_presets` `plan`.
2. If a tag is missing, `account_tags` `ensure`. If a custom list is missing, `account_lists` `ensure`. A named list such as Tax Delinquent is the custom list unless they asked for the system list.
3. Show the operator the missing pieces.
4. After they say yes, commit the tag/list creates, then `apply` the folder and presets.

## Daily Sprint

Folder `Daily Sprint`. Pass the custom list.

| Preset | Filter |
|---|---|
| Needs skipped | no phone, never skip traced, 0 call attempts, on the list |
| Ready to call | has phone, 0 call attempts, on the list |
| Attempt 1 / 2 / 3 | has phone, follow-up, call attempts 1-1 / 2-2 / 3-3 |
| Skipped no numbers | no phone, skip traced, 0 call attempts |

## Call then SMS

Daily Sprint, then **Ready for SMS** at call attempts 3-3 and SMS 0-0, then SMS Attempt 1 / 2 / 3 at those same call attempts.

## Niche Sequential

Texts first, then calls, then mail. Needs its tag (`Courthouse Data` unless they name another).

## Dream 100

Do not build this unless the operator asks. Folder and list `Dream 100`. Tags: REISift Skipped, SmartSkip, Direct Skip, Trestle. Stages: needs DataSift skip, then each vendor, then Ready to Call when every tag is on and the record has a number.

SiftMap saved filters are `siftmap_filter_presets`. That API has no folders.
