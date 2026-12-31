# Set up SiftPhone

Work a saved DataSift call list one record at a time. A human places each call.

[How SiftPhone fits into SiftOS (AI Operator)](SIFTOS.md) covers the workflow, responsibilities and a first test.

Finish the development environment in [`START_HERE.md`](../../../START_HERE.md) in the AI Operator repo first. That covers the editor, Git, and connecting Supabase and Fly. Do not create the Supabase project or the Fly app by hand.

When those connections are on, ask the AI: "Set up SiftPhone." Order is fixed. First the AI creates a new Supabase project. Then it builds that database. Then you create the admin on the local login, which writes that user into Supabase. The Fly app is last, in the Fly account you already connected. The employee database is not this one, and this phone is not a process on the employee Fly app.

You need a DataSift Open API key and a Twilio account. The DataSift key is the only DataSift credential. No email, no password, no JWT. The phone runs on your machine before that project exists. Users stays closed until the AI finishes setup, so a team cannot be added yet.

Do it in this order.

1. Copy this folder out and install it. Section 1 and section 3.
2. The AI creates the Supabase project and builds the database. You paste three keys into this phone's `.env`. The service role is the one the AI often cannot read. Section "Service role key".
3. Run the server. Sign in. Click through records. That is the test, before any phone call.
4. Connect Twilio. Account setup, the API key, and 10DLC are in [guides/twilio.md](guides/twilio.md). Voice does not wait on 10DLC.
5. A live call on the laptop, before Fly, needs the temporary public URL in Connections. Skip it if you are only clicking through records.
6. Fly is last. After `PUBLIC_BASE_URL` is the Fly address, the temporary URL field is gone.

## 1. Its own repo

The AI copies this folder into its own git repository, separate from the AI employee repo. You do not commit the phone inside the employee repo. Add that folder to the same workspace as the employee repo. Build path: [`guides/HOW_TO_CREATE_AN_APP.md`](../../../guides/HOW_TO_CREATE_AN_APP.md). When employees need to call the phone, ship `API.md` and `clients/siftphone.py`, then copy that client into the employee repo `clients/` folder.

## 2. Ask the AI

With Supabase and Fly connected, tell the AI to set up this phone. It follows the section at the bottom of this file. You do not run the SQL, create the project, or type the keys.

The AI asks you what email and password to use for the admin. It does not invent one. That login is written into Supabase. You change it later under Profile by typing the current password and a new one. Deploy comes after that user exists, so the Fly URL is the same login. Until you sign in, you do not get past that page. An admin then creates everyone else with a temporary password and sets the number each person calls from.

## 3. Install and start

```bash
npm install
npm run dev
```

| Process | Address |
|---|---|
| The app | http://localhost:5173 |
| The local API | http://localhost:8787 |

Leave that terminal open. Ctrl+C stops it. A restart clears the connected session. You connect again from the app.

`npm run build` typechecks the server and builds the web app. `npm start` runs the server only. Day to day is `npm run dev`.

## 4. Connect DataSift

Open the app, go to Connections, and paste your Open API key. Each person uses their own key. Records and saved filters are the ones that key can see.

DataSift: Settings, Integrations, Open API.

The key stays in the local server's memory. It is not written into this folder. Do not paste it into Discord.

## Service role key

The phone's `.env` needs three Supabase names. Two of them, the project URL and the publishable key, the AI can write. The third is `SUPABASE_SERVICE_ROLE_KEY`.

The connection that creates the project cannot read that key. You copy it yourself.

1. Open the SiftPhone project in Supabase. Project Settings, API keys.
2. Copy the secret key. It starts with `sb_secret_`. That is the current name for the service role key. The legacy one is the long `service_role` key that starts with `eyJ`. Either one goes on this line. Do not use the publishable key or the anon key.
3. Paste it in this phone's `.env`: `SUPABASE_SERVICE_ROLE_KEY=...`
4. Save the file. Restart `npm run dev`.

That file stays on the machine. Do not commit it. Do not paste the key into chat. Creating users fails until this line is set. Signing in still works with the publishable key.

## 5. Connect Twilio

Create the Twilio account first. The steps, including the API key and 10DLC, are in [guides/twilio.md](guides/twilio.md). Then paste three values. The app does the rest.

| Field | Where |
|---|---|
| Account SID | Twilio Console home. Starts with `AC` |
| API Key SID | Console, Account, API keys and tokens, Create API key. Twilio calls this Client ID. Starts with `SK` |
| API Key Secret | Twilio calls this Client Secret. Shown once, when that key is created |

If the Client ID does not start with `SK`, that was an OAuth app. Go back to API keys and tokens and create a Standard key. The secret has to belong to that same `SK` key. A deleted key, or a Twilio account with a negative balance, is rejected.

You do not paste the Account Auth Token. You do not pick an account-wide outbound number. After Validate, the app lists the numbers on the Twilio account and creates a TwiML app named SiftPhone. Each person calls from the number on their user.

Buy a voice-capable number first if the account has none: Console, Phone Numbers, Buy a number.

## 6. A public URL, only until Fly

Twilio has to reach `/twiml/voice`. After the Fly app exists, `PUBLIC_BASE_URL` is that address and Connections does not ask for a URL.

On a laptop, before that, Connections shows a temporary public URL field. A tunnel to port 8787 is one way to fill it. The field goes away once the Fly address is set. Skip it if you are only clicking through records. Demo mode skips both live networks. Do not treat a demo write as a change to the account.

A call rings this page while it is open. There is no mobile app, so a closed laptop does not ring. A stopped Fly machine does not ring either.

## 7. Use it

1. Records shows properties already in the connected account.
2. Select the ones you want and enter Focus mode. One record is on screen. You place the call. Moving to the next record does not dial it.

Disposition is previewed before it is written to DataSift.

## Click to call from DataSift

Settings, Chrome. The download comes from this phone. After the Fly app is up, each person signs in at that address and downloads it there. They do not need the code. Unzip it on their computer. `chrome://extensions`, Developer mode, Load unpacked. Pick the folder that contains `manifest.json`. Not the Chrome Web Store.

Stay signed in. A Call button shows up beside numbers on DataSift. The click brings this tab to the front and dials. Hang up on this phone. The microphone stays here. DataSift cannot become the phone.

## 8. After the AI connects it

This phone is temporary. SiftPhone is for dispositions until the same phone is inside DataSift. It is cheaper than renting a dialer. When that ships, you will not need this app.

On Connections, each person pastes their own DataSift Open API key. Twilio is the three shared values (Account SID, API Key SID, API Key Secret). Profile is your name and the number you call from. Numbers is where an admin names a line, marks the batch (Cold calling, SMS, Direct mail, or Other), and buys a US or Canada local number through the Twilio API. Credit and auto recharge stay in the Twilio console. This app does not take payment. If a number is someone's default, the row shows their name. Users is where that admin invites people, checks which batches they can use, and sets each person's outbound number. A cold caller only sees the batches you checked. Twilio stores the number, its internal name, and the URL it should open. It does not store the job or the person.

A call to one of those numbers rings every open SiftPhone and the banner names the line. Each person dials out from the number on their profile. Leave the machine running. A stopped machine does not ring. ngrok is only for a laptop. Fly's address replaces it.

Twilio has no voicemail box and no user profile. A saved greeting is a recording this app keeps and plays. `<Record>` captures audio on a live call and hands back a URL. `<Play>` plays a URL you already have. Nothing in the Twilio number settings says "this number's voicemail is this file" or "this number belongs to Casey." Both of those are rows in this phone.

## For the AI

Do this when the operator asks to set up the phone, after `START_HERE.md` and the Supabase and Fly connections in the tool guide (`guides/SETUP_CURSOR.md`, `guides/SETUP_VS_CODE.md`, or `guides/SETUP_CLAUDE_DESKTOP.md`). If either connection is missing, stop and point them at that guide. Do not walk them through creating projects by hand.

This phone is its own git repo, its own Supabase project, and its own Fly app. The employee database is not this one. The employee Fly app runs a Python image, so this Node app cannot be a process on that app. Do the Supabase project and the database before `fly launch`. That launch creates a new app in the Fly account they already connected. It does not create a second Fly account.

1. Copy `SiftStack/apps/SiftPhone` into a new folder that is not the employee repo, and make that folder its own git repo.
2. With the Supabase connection, create a new project in their organization. Confirm the cost before creating it. Stop there. Do not create the Fly app yet.
3. Build the database. Run `supabase/softphone.sql` on that new project with `execute_sql`. That builds `profiles`, `twilio_lines`, and `user_datasift_keys`. This app never sends mail.
4. Put `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` in this phone's local `.env`. If the connection cannot read the service role, have them copy it from the Supabase project settings into that file themselves. Never print a key.
5. Ask what email and password to use for the admin. Do not invent either. Create that user in this project. No email is sent. They sign in with those on the local login page. They change the password later under Profile, current password then a new one. The app stays on the login page until that sign-in succeeds.
6. Only after that user exists, create the Fly app from this phone's repo and deploy it. The app name is whatever they choose. Change `app` in `fly.toml` from `your-softphone` to that name before launch. Do not reuse someone else's app name. Create a volume named `phone_data` in the same region, then deploy. Set `PUBLIC_BASE_URL` to `https://that-name.fly.dev` and set the same three Supabase names as secrets. The extension download uses that address, so Call opens this Fly app, not a fixed name and not localhost. Fly serves the download at Settings, Chrome. Do not tell people to find it in the repo. The Fly URL is login only. The admin already exists, so do not create another one there. The hosted app refuses to create the first user. They sign in with the email and password from the computer. An admin adds people under Users with a temporary password and shares it themselves. They change it under Profile by typing the current password and a new one. Then connect DataSift and Twilio under Connections. Each person downloads the extension from that Fly page and pastes their own DataSift key.

## Keys

Leave the defaults in `.env.example` alone. Filling the Connections form is the path. If you do put keys in a `.env` in the Desktop copy, that file stays on that machine. The class `.env` is a different file and is not read by this app.
