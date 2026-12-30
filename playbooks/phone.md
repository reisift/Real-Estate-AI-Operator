# Phone

Call records already in the account. **Not an employee.** SiftPhone is the dialer. A person places the call. Reed can draft what to say. The schedule sits on whoever owns prospecting, not in the app.

**Not live as an employee tool yet.** SiftPhone is a live Fly app. Employees still need `API.md` and `clients/siftphone.py` copied into this repo's `clients/` before an agent can call it. Call recordings are not wired. Coaching skills wait on that.

Cold volume stays off this number. Bulk SMS is SiftSMS.

## When to use which path

| Ask | Run |
|---|---|
| Call this record / work the call preset | This playbook. SiftPhone |
| What do I say | Reed, from `brain/sales/` and the live record |
| Text them | Bulk SMS playbook |
| Grade a call | Paste a transcript until recordings exist |

## Order

For a preset, follow the [shared marketing workflow](README.md#marketing-across-apps). Use the existing preset skills. Recheck contact restrictions and ownership before presenting each record to the human caller.

1. If they did not name a record or a preset, ask once.
2. Confirm the record is in DataSift and has a callable number. Skip trace first when numbers are missing. Preview. Wait for yes.
3. Operator sets up SiftPhone if it is not running.
4. A person places the call on SiftPhone. Reed does not dial.
5. Outcome lands on the DataSift record: a note, a status, a task. Preview until the operator says yes. Do not invent an activity-log POST.
6. A real new lead goes to Roma / lead management. Reed stops when they will talk to a person.

## Reply

Say the record, the number status, and that a person places the call. If SiftPhone is not callable from the employees, say that and stop. Do not say a call was placed.

## Not this playbook

- Bulk SMS
- Cold email
- Reed dialing
- Deep prospect
