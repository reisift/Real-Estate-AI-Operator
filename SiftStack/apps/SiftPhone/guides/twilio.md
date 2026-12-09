# Set up the Twilio account

Voice and text are separate. A call does not need 10DLC. A text to a US mobile number does.

This phone does not create the Twilio account, take payment, or register a brand. You do that in the Twilio console. Then you paste three values into Connections.

## 1. The account

1. Create the account at [twilio.com](https://www.twilio.com).
2. In the console, add credit and turn on auto recharge. Buying a number fails when the balance is empty. This phone never charges a card.
3. On the console home, copy the Account SID. It starts with `AC`.

## 2. A phone number

Console, Phone Numbers, Buy a number. Buy a US or Canada local number.

- Voice is required to place and receive calls.
- SMS is required only if this number will text.

You can buy more later from Numbers inside this phone. Credit still comes from the Twilio console.

## 3. The API key

Console, Account, API keys and tokens, Create API key. Choose Standard.

Twilio shows two names for the same key:

| Twilio calls it | You paste it as | Starts with |
|---|---|---|
| Client ID | API Key SID | `SK` |
| Client Secret | API Key Secret | shown once |

If the ID does not start with `SK`, that was an OAuth app. Delete it and create a Standard key. The secret has to belong to that same `SK` key. You do not paste the Account Auth Token.

## 4. Connect it in this phone

Connections, the Twilio card. Paste the Account SID, the API Key SID, and the API Key Secret. Validate.

The phone lists the numbers on the account and creates a TwiML app named SiftPhone. Each person calls from the number on their profile. There is no account-wide outbound number.

Until the phone is on Fly, a live call also needs the temporary public URL on that same card. After Fly, that field is gone and Twilio uses the Fly address.

## 5. 10DLC, only for US texting

US carriers block application-to-person texts until the sender has a registered brand and campaign. That registration is called A2P 10DLC. Calling is not part of it.

This phone reads the registration. It does not submit it. After Twilio is connected, Refresh numbers. Connections shows SMS / 10DLC.

Do this in the Twilio console, under Messaging, then Regulatory Compliance:

1. Create the customer profile. Legal business name, address, website, and the EIN for a standard brand.
2. Register the brand. Standard is a real business. Sole proprietor is the low-volume path and has a lower daily cap. A mock brand is only for tests. Mock traffic is not delivered to real handsets.
3. Create a Messaging Service, then a campaign on it. The use case has to match the texts you send, such as customer care or marketing. You will write sample messages and the opt-in, opt-out, and help text.
4. Add the SMS number to that Messaging Service. A number that is not on the campaign is not a registered sender.
5. Wait. Brand and campaign review is not instant. Come back to this phone and Refresh numbers.

Ready means the account has a brand and the number you text from is on a campaign. If the summary says a brand exists but no campaign, finish step 3. If a campaign exists but the number is not on it, finish step 4.

Voice keeps working while that review is pending.
