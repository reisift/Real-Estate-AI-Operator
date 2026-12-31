# SiftPhone

Work a saved DataSift call list one record at a time. A human places each call.

[How SiftPhone fits into SiftOS (AI Operator)](SIFTOS.md) · [Set up SiftPhone](SETUP.md)

SiftPhone. Temporary, for dispositions, until the same phone is inside DataSift. Cheaper than renting a dialer. Finish `START_HERE.md` in the AI Operator repo, including Supabase and Fly. Then ask the AI to set up this phone. It creates the Supabase project, builds the database, and only then the Fly app. The phone runs locally before that. Once the Supabase keys are in `.env`, the local page is the same login, and creating the admin there writes that user into Supabase. Fly then opens to that login with the admin already in place. Users tells you to finish setup before a team can be added. Connections takes the DataSift key and the Twilio key. Each person calls from the number on their user. Numbers shows their name on that line. Atlas, Diggs, Roma, and Quinn do not run it.

The calling workflow uses two views.

| Surface | What you do |
|---|---|
| Records | The properties already in the connected DataSift account |
| Focus mode | The records you selected, one at a time. You dial. It does not dial the next record for you |

The phone stays registered while this page is open. A call to the Twilio number you picked rings here. Answer or Decline. A closed laptop does not ring. There is no mobile app.

This folder is the phone. Click-to-call is Settings, Chrome. The Fly app serves the download. People sign in there and unzip it on their computer. A click brings this tab to the front and dials. Hang up on this phone. DataSift only gets a Call button.

## Run it somewhere else

Copy this folder out of the AI Operator checkout before you install or start it. A Desktop folder is the right place. `node_modules` and the Twilio session should not land inside the class repo.

Setup, in order: [SETUP.md](SETUP.md). Twilio account, API key, and 10DLC: [guides/twilio.md](guides/twilio.md). A temporary public URL is only for a laptop, until Fly.

## Saved Records filters

Open Filter Records to load the first page. The picker requests up to 25 entries per page (five in the built-in demo). Changing pages clears the draft selection. Applying a preset loads matching records separately. Simultaneous requests for the same page share one read per key. A rate-limit response pauses preset browsing for that key. Other deployments do not share this process-local cooldown.

Run `node --import tsx --test tests/presets.test.ts` after installing the app dependencies. The tests use a fake DataSift response.
