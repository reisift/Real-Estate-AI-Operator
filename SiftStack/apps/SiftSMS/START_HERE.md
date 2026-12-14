# SiftSMS

This is the texting app. A skill writes the message. This app sends it after a person approves the send. Atlas, Diggs, Roma, and Quinn do not sit on the thread.

It is its own Fly app and its own Supabase project, the same shape as SiftFTM. That is not how this folder runs today. The agent keeps a SQLite file at `output/sms_agent` and a smrtPhone session file on the machine that starts it. Vendor hosts (`phone.smrt.studio`, `api.smartercontact.com`, `apiv2.reisift.io`) are already remote. The app's own address is not.

Two jobs:

| Job | Who sends | Where the code is |
|---|---|---|
| Bulk campaign | Smarter Contact. The API can create a contact, read a thread, enroll a contact in a workflow that already exists, and save a draft. It cannot create the campaign or send the first text. That step is still a browser login, and a person approves the send. | `smarter_contact_*.py`, `smarter-contact-setup.md` |
| One text | Twilio first. smrtPhone is optional, and that path is already here (`SMS_AGENT_TRANSPORT`: api, session, or auto). Twilio is not wired in this folder. | `sms_agent/` for the thread, reply, and gates. `mms_sender.py` is the smrtPhone picture send. |

A finished text is posted on the DataSift record's message board. `sms_agent/crm.py` `post_note` does that. `smarter_contact_land.py` posts the land deal card the same way.

These stay outside this folder. They call the app. They are not the app.

- `src/agents/autopilot/textlane.py` stages a batch for Smarter Contact. It never sends.
- The dialer is SiftPhone. SiftSMS does not ship one.

Run a script from the SiftStack folder, for example `python apps/SiftSMS/smarter_contact_templates.py --check`.
