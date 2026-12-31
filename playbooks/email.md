# Email (Reed)

Email a pile of records already in the account. **Not an employee.** Reed owns the reply. Atlas picks the market. Quinn builds the preset. A campaign is SiftEmail. One approved email is Gmail. The schedule sits on Reed, not in the app.

**Not live yet.** The app-local client is for synthetic rehearsals only. Operator has no live campaign client. Do not claim a campaign launched or a reply was written back. Until that client exists, draft in chat and stop.

DataSift sequences and Gmail follow-up are for leads. They are not cold campaigns.

## When to use which path

| Ask | Run |
|---|---|
| Where should we email / which market | Atlas `market_analysis`, or the one Atlas skill they named |
| Build the email preset | Quinn `records_filter_presets` |
| Email this preset / run a campaign | This playbook. SiftEmail |
| One email to one record | Gmail, after a person approves. Not a campaign |
| What do I say back | Reed, from `brain/sales/` and the live record |
| Text them | Bulk SMS playbook. Not this one |

A full email campaign uses this playbook. A single piece uses that skill alone.

## Order

Follow the [shared marketing workflow](README.md#marketing-across-apps). Use Quinn’s existing Records preset skill. Reed uses the selected skill’s structure and approved copy rules. The campaign app receives the reviewed selection. Keep new matches for the next run.

1. If they did not name a market or a preset, ask once.
2. Atlas runs `market_analysis` when they asked where to email. If they already named the preset, skip Atlas.
3. Quinn builds or opens one Records folder and one email preset. Preview first. Commit only after the operator says yes. The preset holds the records. The app does not pick it.
4. The preset excludes Do Not Market, DNC, sold, not interested, opted out. One property per owner. Copy a close preset with `show` when needed. Do not invent a filter key.
5. Count the preset. Email needs an address on the record. One checked email per owner, the one whose name part carries the owner's name. Do not email every address on the record. Skip trace only when they also need a phone.
6. Operator sets up SiftEmail if it is not running. Instantly and ZeroBounce stay on the app. They do not go on the employee `.env`.
7. Reed follows the assigned skill and passes only the reviewed audience and content to SiftEmail. The app never sources a list or calls a research skill.
8. A person approves the launch.
9. Once connected, SiftEmail will submit the approved batch to the provider. Read status through the API and verify delivery separately.
10. Replies come back through the API or a webhook. Reed sees them. A stop, not-interested, or wrong person leaves Instantly. A hand raise goes to a person. Nothing is sent back by email automatically. A follow-up goes out only after approval.
11. Suppress opt-outs, wrong recipients and disqualified contacts immediately, including deaths and sales discovered after loading. Pause outreach on a human takeover. Suppression cannot wait for a record update. Return the result for the permitted note, tag, status or DNC change through `datasift_account`. Preview and obtain approval before writing.
12. Quinn's KPI brief is the scoreboard.

Keep campaign enrollment separate from a one-to-one follow-up. Cold volume stays off the operator's Gmail.

## Reply

Say the preset, the count, that one address per owner is the send, and that nothing launched until a person approved. Copy numbers from the tools. If SiftEmail is not callable, say that and stop. Do not say a campaign was sent.

## Not this playbook

- One-off Gmail to a lead already in conversation, unless they asked for that one send
- Bulk SMS
- DataSift sequences as a cold campaign
- Reed launching Instantly himself
