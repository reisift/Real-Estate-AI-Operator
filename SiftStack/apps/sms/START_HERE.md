# SMS app

This is not part of the class runtime. Atlas, Diggs, Roma, and Quinn do not sit on the text thread.

A skill such as `text-touch-builder` or `dispo-deal-blast` writes the message. This app is what would send it, after a person approves the send.

The provider is the choice:

| Provider | Notes already in this folder |
|---|---|
| Smarter Contact | `smarter-contact-setup.md`. The API can create one contact, read a conversation, enroll one contact in a workflow that already exists, and save a draft. It cannot create a campaign or send the first text. A campaign still means a browser step, and a person approves every send. |
| Twilio | Not wired in this repo. Add it as its own provider page when you want it. Same rule: the agent drafts, a person sends. |

The texting machine is in this folder. Nothing for it lives under `SiftStack/src`.

| What | Where |
|---|---|
| Two-way agent (send, reply, gates, Smarter Contact inbound) | `sms_agent/` |
| Smarter Contact templates, setup, launch, audit | `smarter_contact_*.py` and `smarter-contact-setup.md` |
| SmrtPhone MMS walkthrough | `mms_sender.py`, `mms_inbox_snapshot.py` |

Run a script from the SiftStack folder, for example `python apps/sms/smarter_contact_templates.py --check`.

Each provider, when it is built, is its own small service: its own `requirements.txt`, its own machine on the **same** Fly app as the team, not a second Fly project. Keys go in the Apps section of `.env.example`.

Do not turn on `SMS_AGENT_*` from the old SiftStack texting service. Those names are listed in `.env.example` so you can see them. They are unused here.
