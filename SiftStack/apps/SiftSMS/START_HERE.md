# SiftSMS

SiftSMS carries approved texts to the provider and returns delivery events and replies. Atlas supplies market criteria, Quinn uses the existing Records preset skill, and Reed follows the message structure in his assigned skill. See the [bulk SMS playbook](../../../playbooks/bulk-sms.md).

Build path: [`guides/HOW_TO_CREATE_AN_APP.md`](../../../guides/HOW_TO_CREATE_AN_APP.md). This app still needs `API.md` and `clients/siftsms.py`. Copy that client into the employee repo `clients/` folder before Reed can call it. Prefer moving this app to its own project folder and adding that folder to the workspace.

It is its own Fly app and its own Supabase project, the same shape as SiftFTM. That is not how this folder runs today. The agent keeps a SQLite file at `output/sms_agent` and a smrtPhone session file on the machine that starts it. Vendor hosts (`phone.smrt.studio`, `api.smartercontact.com`, `apiv2.reisift.io`) are already remote. The app's own address is not.

Two jobs:

| Job | Who sends | Where the code is |
|---|---|---|
| Bulk campaign | Smarter Contact. The catalog loader contains campaign creation and start calls. Verify support for the connected account before relying on them. Keep the manual launch path available. Report provider acceptance and actual delivery separately. | `sms_agent/sc_load.py`, `smarter_contact_*.py`, `smarter-contact-setup.md` |
| One text | Twilio first. smrtPhone is optional, and that path is already here (`SMS_AGENT_TRANSPORT`: api, session, or auto). Twilio is not wired in this folder. | `sms_agent/` for the thread, reply, and gates. `mms_sender.py` is the smrtPhone picture send. |

A finished text is posted on the DataSift record's message board. `sms_agent/crm.py` `post_note` does that. `smarter_contact_land.py` posts the land deal card the same way.

These stay outside this folder. They call the app. They are not the app.

- `src/agents/autopilot/textlane.py` stages a batch for Smarter Contact. It never sends.
- The dialer is SiftPhone. SiftSMS does not ship one.

Run a script from the SiftStack folder, for example `python apps/SiftSMS/smarter_contact_templates.py --check`.
