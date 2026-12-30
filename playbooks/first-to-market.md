# First to market

New distress, before a nationwide stacked list has it. The strategy is one records-page filter preset. Whatever matches that preset is the work. **Not an employee.** The county pull is SiftFTM. SiftMap auto-add is the other intake. Quinn can build the preset. The schedule sits on whoever owns marketing, not in the app.

**Not live for students yet.** SiftFTM still needs `clients/siftftm.py` written, then copied into this repo's `clients/`, before an employee can call it. Settings rules on upload still have to apply. Do not claim a county pull ran from Discord.

Data gets there two ways. Both feed the same preset. Neither is the strategy.

## When to use which path

| Ask | Run |
|---|---|
| Pull today's county notices | This playbook. SiftFTM |
| Obituaries or another SiftMap feed | SiftMap filter with auto-add. Same preset |
| Where should we market | Atlas `market_analysis` |
| Text / email / call the records in the preset | Bulk SMS, email, or phone playbook. Same records, different send |

## Order

1. If they did not name a county or a list type, ask once.
2. County path: SiftFTM pulls that county's notices. Check with the account client's `find-record` first so an address already on the account is not a second record. Upload lands on the records page.
3. SiftMap path: save the filter, turn auto-add on only after the operator says yes. Auto-add spends property usage. Look at the records page before a new download.
4. Follow the [shared marketing workflow](README.md#marketing-across-apps). Quinn uses the existing Records preset skill for saved filters. County and SiftMap sources update the records. A matching record appears automatically when the preset is queried. Intake never authorizes outreach.
5. After the records are in, stop. Texting, email, calling, skip trace, and deep prospect are other playbooks pointed at the same preset.

## Reply

Say the county, the list type, how many rows came back, and how many were new. If SiftFTM is not callable, say that and stop.

## Not this playbook

- Bulk SMS, email, or the dialer
- Deep prospect
- A second list system beside the preset
