---
type: help-article
feature: integrations
updated: 2026-06-26
source: https://intercom.help/reisift/en/articles/7047217-setting-up-smrtphone-integration
---
# Setting up smrtPhone Integration

DataSift help article, last updated 2026-06-26. [Read it online with pictures](https://intercom.help/reisift/en/articles/7047217-setting-up-smrtphone-integration). If a screen looks different from a step here, trust the screen.

[Watch the video](https://www.loom.com/share/ecc1fd4a942b46229b02d3ad587285d3)

### UPDATE: The Predefined Call Statuses in smrtPhone will now update the Phone Status in DataSift. Please see Call Statuses for more information.

**smrtPhone** is an all-in-one phone system that allows sales-driven businesses to make more calls, send more texts, and close more deals. The cloud-based phone, multi-line power dialer, full featured mobile app, customizable call flows, and robust suite of user management tools flex and grow with you. Focused on delivering deep integration with your CRM, smrtPhone powers greater automation, reduces time spent on clerical tasks, and gives valuable insight enabling you to do business better.

**Follow this link to create an account:** **[https://smrtphone.io/datasift](https://smrtphone.io/datasift)**
Enter in Promo Code **DATASIFT30** to receive 30% off your first 3 months with smrtPhone.

**smrtPhone Integration Features:**

- **Click-to-Call:** Initiate calls directly in DataSift with Click-to-Call and the smrtPhone Chrome Extension.
- **SMS:** Send sms directly in DataSift with our 1:1 SMS feature or through smrtPhone Chrome Extension. View messages in activity log and 1:1 communication inbox.
- **Call & SMS Logging:** Automatically logs call and SMS events in the DataSift activity log, including links to call recordings (if available).
- **Phone Status Updates:** (Business Plan) Predefined Call Statuses in smrtPhone update phone statuses in DataSift (e.g., Correct Number, Wrong Number, DNC).
- **Call Notes Sync:** Notes made in smrtPhone sync to the DataSift Owner Message Board.
- **Video Calling:** Initiate video calls through the smrtPhone extension and access video call recordings (smartphone Pro subscribers only).

## Installing the Integration

smrtPhone can integrate with one CRM at a time. When creating your smrtPhone account, select DataSift as your CRM. Copy the API key from the **Settings** -> **Integrations** -> **smrtPhone** section of your DataSift account, and paste into smrtPhone.

If you already have a smrtPhone account linked to a different CRM, follow **Path 1** from this article: **[Setting up a smrtPhone Account for use in your CRM](https://docs.smrtphone.io/en/articles/5905787-setting-up-a-smrtphone-account-for-use-in-your-crm)** to disconnect from your previous CRM and connect with DataSift.

Next, navigate to the **Admin** -> **API Token** section of your smrtPhone account. Click **Show Token** and copy the API token.

Paste this API Token into the **Settings** -> **Integrations** -> **smrtPhone Data Out** section of your DataSift account and click **Validate Key**.

**Now you'll continue to set up your smrtPhone account by:**

- purchasing or importing your phone numbers
- setting up your Call and SMS flows
- adding your callers
- downloading the smrtPhone chrome extension. **[Click here to install](https://chrome.google.com/webstore/detail/smrtphone/madmbegfpbmnngkiappcjgighagdggid).***
****After installing the extension, you will need to close all browser windows and reopen before attempting to click to call.**

Need more help with setting up your smrtPhone account? Please see **[Getting Started with smrtPhone](https://docs.smrtphone.io/en/collections/3112635-getting-started-with-smrtphone)**

Once your callers are added to your smrtPhone account, navigate back to **Settings** -> **Integrations** -> **smrtPhone** in your DataSift account, and map the smrtPhone users to their DataSift username. This allows us to show which caller made the calls within the activity log.

## How it Works

With the smrtPhone integration, you can call using the click-to-call features or by selecting the Call option in the chrome extension. SMS can be sent through the 1:1 communication inbox within the record, by clicking the message icon next to the phone number, or by selecting the Message option in the chrome extension.

The call and sms events will be logged to the activity log. If the call was recorded, there will be a link to the recording within the activity log.

Once a call is made or SMS is sent, the owner will be added as a contact in smrtPhone.

When the contact is added, you can search by contact name or phone number in the chrome extension to make calls or send sms.

## Making Calls

Open the record you want to call or text, then click the **phone icon** next to the phone number. You can also call from the smrtPhone chrome extension by selecting the **Call** option.

When clicking the phone icon, the chrome extension should open and begin dialing.

**Note: In order to call you must have the chrome extension installed and pinned to your browser and have purchased at least one number in smrtPhone.**

If you have not installed the extension please **[Click here to install](https://chrome.google.com/webstore/detail/smrtphone/madmbegfpbmnngkiappcjgighagdggid).***
****After installing the extension, you will need to close all browser windows and reopen before attempting to click to call.**

The settings in the smrtPhone chrome extension determines whether you stay within the browser window (chrome icon) or the call opens within your smrtPhone account (phone icon). We recommend toggling to the chrome icon so you can stay within your DataSift account when a call is made.

## Inbound Calls

If you receive an incoming call from a number that is NOT already in your DataSift account, an incomplete owner record will be created. To add this number to an existing record:

1. Search the phone number on the Owner Records page.
2. Edit the contact and enter in the name and mailing address of the owner. If the owner is already in your account, this will merge the new owner with the existing one.
3. If the property record is NOT already in your account: add the property record by selecting Add New Property from the Property Records page and enter in the owner information and property address. After this information is added, it will add the record to the owner's profile.

## Call Attempts

Call Attempts do not automatically update through the smrtPhone integration at this time. After a call is made, you can increment the attempt within the property record:

## Call Statuses

When using the Predefined Call statuses in smrtPhone, the Call Statuses will update the phone statuses in DataSift (Business Plan subscriptions).

To use the predefined call statuses, navigate to the Admin -> DataSift Setup section of your smrtPhone account, and toggle Predefined Statuses on:

**The Predefined Statuses are:**

**The chart below shows what each Call Status will update:**

| **Call Status in smrtPhone** | **Phone Status in DataSift** |
|---|---|
| Correct Number | Correct |
| Wrong Number | Wrong |
| Dead Number | Dead |
| DNC Wrong | DNC & Wrong |
| DNC Correct | DNC & Correct |
| No Answer, No VM* | No Answer |
| No Answer, Left VM* | No Answer |
| No Disposition | No phone status updates |
| Solicitor | No phone status updates |
| DNC | DNC |

***NOTE:** If the phone number is already marked as correct and you're calling a lead back but can't reach them, select **No Disposition** instead of No Answer to avoid overwriting the correct phone status.

Notes made in smrtPhone will be sent to the Owner's message board. If you want to be able to view the note from the property message board, make notes directly within the record in your DataSift account.

Only the Predefined Call Statuses will update phone statuses in DataSift. Any custom call statuses created will not be included in the integration.

If you are not using the predefined call statuses, you can update the property and phone status manually within the property records as you are calling.

**For more information on property status, phone status, and phone tags, please see:**
[Statuses Explained](https://intercom.help/reisift/en/articles/6418251-statuses-explained)

[Phone Status Overview](https://intercom.help/reisift/en/articles/6216664-phone-status-overview)
[Understanding Phone Tags](https://intercom.help/reisift/en/articles/5520601-understanding-phone-tags)

## Video Calls

To start a video call, open the smrtPhone Chrome Extension, type in the name of the contact or the phone number, then select the Video Call option.

A pop-up notification will prompt you to send an SMS message to your contact with a link for them to join the video call. You can just modify the text of this message, but please do not edit the included link.

To automatically send the invite via sms and open the video call, select **Send Invite & Start.**

If you select to **Start Video Call**, the video call will open but you will need to manually share the link with the contact in order for them to join the call.

**Please note:** If you are not A2P 10DLC approved, you will not be able to send an SMS invite for video calling. You'll need to copy and paste the link and send to the contact using another method.

Video Call Recordings are available for smrtPhone Pro subscribers. If the recording is available, you can access it from your DataSift account by clicking the call event link in the Activity log within the record.

**For more information on video calling, please see smrtPhone's documentation**: **[smrtPhone Video Calling](https://docs.smrtphone.io/en/articles/7110032-smrtphone-video-calling)**.

## Sending SMS

To send SMS using our 1:1 Communication feature, click your smrtPhone number and select which phone number you want to send SMS from.

Then select which number you want to send the message to.

Type in your message, and click send. Messages will need to be 160 characters or less.

SMS can also be sent by clicking the **messaging icon** next to a phone number, or through the chrome extension by selecting **Message**.

## Refreshing Numbers

When purchasing new phone numbers, select the Refresh icon located to the right of the Send to number to refresh your phone number list and bring in any new phone numbers.

## Filtering SMS

You can also filter the messages. To filter for messages sent from a specific smrtPhone number, click the filter icon and select the number you want to filter by.

## Troubleshooting

If the contact is added in smrtPhone and the owner does not exist in DataSift, a new "Incomplete" owner record will be created. To access this record, search by owner name or phone number from the Owner Records page.

Open the Owner Record, and click the pencil icon to fill in any additional details for the owner.

The dispositions or post call options in smrtPhone are not related to the click to call integration. We are working on a direct integration with their bulk dialer, smrtDialer. Once this is complete, the dispositions will push to DataSift through smrtDialer. This inbound integration will be available on our Business plan.

**Having trouble with click to call?**

If you would like one-click dialing or texting from within DataSift, you must have the **[smrtPhone Chrome Extension enabled](https://chrome.google.com/webstore/detail/smrtphone/madmbegfpbmnngkiappcjgighagdggid).** Need help downloading? see **[Activate the Chrome Extension to enable Click-to-Call in DataSift CRM](https://docs.smrtphone.io/en/articles/6884652-activate-the-chrome-extension-to-enable-click-to-call-in-reisift-crm)** After installing the extension, close all browser windows and reopen before attempting to make a call. smrtPhone will need permission to access at minimum, microphone, sound, javascript, and third-party sign-in.

**smrtPhone chrome extension not opening?**

Make sure the smrtPhone Chrome Extension is **pinned** to your browser and that you’re **logged in**. If the extension is pinned and you're logged in but it still won’t open, please contact **smrtPhone support** for troubleshooting. DataSift only links to the extension—smrtPhone support can assist with any extension-related issues.

**Not seeing call or SMS events on the activity log?**

Check the API key from within the Admin -> DataSift section of your smrtPhone account and make sure it matches the API key in the Settings -> Integrations -> smrtPhone section of your DataSift account. If it does not match, copy and paste the API key from DataSift, and update it in smrtPhone.

**1:1 SMS Message Failed to Send?**

Check the api keys under the Settings -> Integrations -> smrtPhone section of your DataSift account.

The Data IN API Key in DataSift should match the API key listed under the Admin -> DataSift setup section of your smrtPhone account. If it does not match, copy the Data In API key from DataSift and update the key in smrtPhone.

The Data out API Key should match the API token located in the Admin -> API Tokens section of your smrtPhone account. If it does not match, copy the API token from smrtPhone and paste into the Data Out section of DataSift. Click Validate key.

**Not seeing smrtPhone users listed under the Integrations section for DataSift?**

Check the API keys and confirm they are correct. This can also happen if you had a previous smrtPhone account integrated with your DataSift account. If you previously integrated with a different smrtPhone account, canceled it and created a new one, reach out to smrtPhone support so they can help with deleting the old integration. Once the old integration is deleted, you should be able to re-integrate with the new account.

🆘 **Need more help?** Message our support from within your account by clicking **Talk to Us. 🙂**

### Related Trainings

[1:1 SMS Communication](https://intercom.help/reisift/en/articles/8130187-1-1-sms-communication)
[smrtDialer Integration](https://intercom.help/reisift/en/articles/8863976-smrtdialer-integration)

[Owner Records Overview](https://intercom.help/reisift/en/articles/6516091-owner-records-overview)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/7047217-configurando-a-integracao-com-smrtphone)

[View in Spanish here](https://intercom.help/reisift/es/articles/7047217-configuracion-de-la-integracion-con-smrtphone)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9160490-pag-setup-ng-integrasyon-ng-smrtphone)
