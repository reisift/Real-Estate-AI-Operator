# Deep prospect (Diggs)

Research one address already in DataSift. **Not an employee.** Diggs owns the research. SiftDeep is the machine that opens county files, obituaries, the person, and relatives. The schedule sits on Diggs, not in the app.

**Not live yet.** SiftDeep still needs `clients/siftdeep.py` copied into this repo's `clients/`. Diggs has no queue skill. Do not claim a deep prospect ran. Until that client exists, look the record up and stop.

This app does not add properties. SiftFTM or a person put the record there. Deep prospecting is not skip trace.

## When to use which path

| Ask | Run |
|---|---|
| Look up this record | Diggs `datasift_record_lookup` |
| Skip trace / find numbers | DataSift skip trace on the account client. Preview first |
| Deep prospect this address | This playbook. SiftDeep |
| Who owns it / heirs, paste a finding | Diggs. Do not queue SiftDeep unless they asked for the machine |

A full deep prospect uses this playbook. A single lookup uses that skill alone.

## Order

1. If they did not name an address or a record, ask once.
2. Confirm the record is already in DataSift. If it is not, say so. Do not add it from this playbook.
3. Diggs reads the record. If numbers are missing, skip trace first. Preview the credit spend. Wait for yes.
4. Operator sets up SiftDeep if it is not running. The playbook names the app. The app does not own the day.
5. Diggs queues the confirmed address through `clients/siftdeep.py`. For a list, follow the [shared preset workflow](README.md#marketing-across-apps) and retain the selected record IDs. Track one job per record.
6. SiftDeep claims the job, opens the other platforms, and writes one breakdown.
7. Return the findings to Diggs. The SiftDeep worker can post a note in commit mode. Choose one approved writer and check for a prior receipt before retrying. A PDF filename in a job is only a reference. With approval, use the account client’s `upload-document` action and verify the attachment on the correct record’s Documents tab. Report a missing or unverified attachment separately.
8. Diggs replies with what was found and what is still missing. Copy the job id. Do not invent heirs.

## Reply

Say the address and job ID. Report research, board note and PDF upload separately. Mark any missing confirmation as pending. If SiftDeep is unavailable, stop without claiming the research ran.

## Not this playbook

- Adding a county row
- Skip trace as the whole job
- Installing `SiftStack/skills/research/deep-prospecting` as a skill
- SMS, email, or the dialer
