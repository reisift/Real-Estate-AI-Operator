---
type: help-article
feature: integrations
updated: 2026-03-30
source: https://intercom.help/reisift/en/articles/8863976-smrtdialer-integration
---
# smrtDialer Integration

DataSift help article, last updated 2026-03-30. [Read it online with pictures](https://intercom.help/reisift/en/articles/8863976-smrtdialer-integration). If a screen looks different from a step here, trust the screen.

[Watch the video](https://www.loom.com/share/6a215d040e6447efab592a12f23592cd)

The **smrtDialer integration** allows you to send records from DataSift to smrtDialer (Professional, Business, Expert and AI plans) and receive updates on property and phone statuses as you make calls (Business, Expert and AI plans).

**Integration Features:**

- Send records directly to smrtDialer without needing to export and upload.
- View call events and recordings (if available) in the DataSift Activity Log.
- Automatically update Property and Phone Statuses in DataSift based on smrtDialer Call Status (Business, Expert and AI plans).
- Sync call notes from smrtDialer to DataSift’s Property Message Board (Business, Expert and AI plans).

**Setup Requirements:**

Before sending records, set up the **smrtPhone integration**. Follow the steps in **[Setting up smrtPhone Integration](https://intercom.help/reisift/en/articles/7047217-setting-up-smrtphone-integration).**

Once the smrtPhone integration is installed, there's no additional integration setup for smrtDialer in DataSift. However, **voicemail and callback recordings must be added to smrtPhone** before you can send records. These recordings are required to create a campaign.

## smrtDialer Outbound Integration

The **smrtDialer outbound integration** allows you to send records from DataSift to smrtDialer directly. This integration is available on our Professional, Business, Expert and AI plans.

**Please note:** **in order to automatically update property and phone statuses in DataSift, you will need** **the Business, Expert and AI Plans.**

## Campaign Setup

❗**Important**: Before sending records, you will need to record the following under the **Media Manager** section of your smrtPhone account. You will not be able to send records through the integration until these items have been recorded.

- **Voicemail Drop**
- **Campaign Callback Message**

The **Voicemail Drop** is a recording that will drop when a contact's voicemail is reached. If a seller or contact rejects your call, the seller's voicemail will kick in, and then you have the option to drop a voicemail and/or finalize the call to move on to the next one. When the recipient rejects a call, the status will show as Completed under the Call Outcome in smrtDialer. This is an automated status from Twilio.

The **Campaign Callback Message** is for multi line dialing only. The callback message will play when you are dialing multiple numbers at once, and more than one number connects.

Typically, this is a simple recording that says you're trying to reach them and you'll call right back. When the agent is finished with the first call, the callback call will be automatically prioritized. You will need a callback message for each of your callers.

**For more information on campaign setup in smrtDialer please review the following documentation in smrtPhone:**
[smrtDialer Campaign Prep](https://docs.smrtphone.io/en/articles/5909651-smrtdialer-campaign-prep)

[Using Recordings in your smrtDialer Campaigns](https://docs.smrtphone.io/en/articles/5356535-using-recordings-in-your-smrtdialer-campaigns)

## Sending Records

To send records to smrtDialer, navigate to the records page and filter and select the records you want to send.

**Tip:** For new campaigns, typically you'll want to filter to exclude all property statuses, phone numbers -> Yes and Call Attempts 0, or exclude all call attempt tags.

Once you have selected the records you want to send, hover over **Send to** and select **Integrations.**

Next, select **smrtDialer**.

### Selecting which Phone Numbers to be sent

The options you select under the phone type, phone status, and phone tags section affect which numbers are sent through the integration. Click to select or de-select the options you want to include.

If this is a new campaign, you'll probably want to send only the "No Status" phone numbers. As long as your records are being updated and managed properly, this should be any phone numbers you have not reached yet.

If you are sending a follow up campaign, for example, following up with contacts who were previously not interested, consider selecting only the "Correct" phone status. This will send just the phone numbers marked as correct.

**Note:** When sending numbers that include certain phone tags, if you select multiple phone tags it will only send the records that have ALL phone tags you select.

### Integration Destination

First, enter the **Campaign Name**. This will be the title of your campaign in smrtDialer.

Next, select the **Rotating Campaign Numbers**. These numbers will be used to dial the campaign.

Now select the **Campaign Voicemail Drop** and **Campaign Callback Message**, for more information on voicemail drops and callback messages, please see the **Campaign Setup** section of this article.

### Tagging

We will automatically tag the property record based on when and where you are sending the records, for example: **smrtDialer MM/YYYY** and **smrtDialer MM/DD/YYYY**.

These tags can be removed by clicking the x next to the tag name, however it is highly recommended to leave the auto tags so you can easily see and filter for when and where the records were sent.

Custom tags can be entered in on the right side of the screen. Custom tags can be used to add call attempts, or tag records with the campaign name.

### Review

Please review all options selected, once you have reviewed and all options are correct, click **Send Contacts** to begin the transfer to smrtDialer.

### Checking the Status of a Transfer

After the records are sent, you can track the progress under the **Activity** -> **Predictive** **Dialer** section of your DataSift account.

Once the status is **complete**, you should begin seeing the records in your smrtDialer account.

### Incrementing Call Attempts

Call attempts do not automatically update through the integration at this time. When you send records to smrtDialer, after the transfer completes you can select all records and go to Manage -> Update Attempts and increment the attempt by 1 to add your call attempt.

smrtDialer Campaign Settings

In smrtDialer, you can select how many lines are dialed at the same time, edit the numbers that are used to dial the campaign, recordings, and choose which numbers are called back again if they appear in the same campaign.

To help prevent re-calling the same numbers that appear on other records in the campaign, consider toggling some call statuses to wrong number.

**Example below:**

**For more information on smrtDialer campaign setup, please see smrtPhone's documentation: [Overview of smrtDialer Setup](https://docs.smrtphone.io/en/articles/5356466-overview-of-smrtdialer-setup)**

**Note:** The above settings is typically how Tyler, DataSift Founder & CEO sets up his campaigns. This is personal preference though, if you prefer to recall other statuses you can toggle these settings on/off as you see fit! 🚀

## smrtDialer Inbound Integration

The **smrtDialer inbound** **integration** allows you to receive information from smrtDialer so that the Property and Phone Statuses update in real time based on the Call Status selected in smrtDialer.

**The inbound integration with smrtDialer is available on our Business, Expert and AI plans.** Call Statuses are automatically setup when you install the smrtPhone integration for DataSift and purchase smrtDialer. There's no additional setup to receive the property and phone status updates.

## How it works

Selecting the **Call Status** options in smrtDialer sends information back to DataSift, updating the property and/or phone status for each record.

For the record to update through this integration, the property address and phone numbers need to exist in both DataSift and smrtDialer.

## Call Statuses

Below are the **Call Status** options in smrtDialer, and the information that will be updated in DataSift once they are selected. **Custom Statuses are not included in the integration.**

**Important:** All DataSift accounts created after February 2023 will have New Lead as a default status. **If your account was created prior to February 2023** and you created a custom status for New Lead. **Please move any records to the New Lead DataSift Default Status and delete or toggle off your New Lead custom status.**

| **smrtDialer** | **DataSift** |
|---|---|
| New Lead | Property Status = New Lead (Default DataSift Status) Phone Status = Correct |
| New Buyer | Property Status = Buyer (Default DataSift Status) Phone Status = Correct |
| Not Interested | Property Status = Not Interested (Default DataSift Status) Phone Status = Correct |
| Follow Up Later | No property or phone status change |
| Sold Property | Property Status = Sold (Default DataSift Status) Phone Status = Correct |
| Listed Property | Property Status = Listed (Default DataSift Status) Phone Status = Correct |
| DNC Correct | Property Status = Not Interested (Default DataSift Status) Phone Status = Correct DNC |
| DNC Wrong | Phone Status = Wrong DNC |
| DNC Unknown | Phone Status = DNC |
| Wrong Number | Phone Status = Wrong |
| Dead Number | Phone Status = Dead |
| Just Correct Number | Phone Status = Correct |

You will notice there are three separate options for DNC.

**Follow Up Later** should be used to finalize the call when the owner does not answer or you reach a voicemail.

**DNC Correct** should be used when the person you are speaking with confirms they are the owner and they request to not be contacted. This option will update the phone status to Correct DNC.

**DNC Wrong** should be used when the person you are speaking with states that you have the wrong number and they request to not be contacted. This updates the phone status only to DNC Wrong.

**DNC Unknown** should be used when the person you are speaking with does not confirm if they are the owner or not and they request to not be contacted. This updates the phone status only to DNC.

**Dead Number** means a number was unable to connect or the number is invalid. If the call fails due a to a dead number, the Dead phone status will automatically be sent. Occasionally a dead number may slip through, or you may reach a fax line. If this happens you can manually select the Dead Number call status.

**Just Correct Number** sends the Correct phone status only. It can be used for instances where you reach a relative or associate of the owner, but cannot determine if it's a lead.

❗**The property status must be toggled to active in order to update through the integration.** If any of the property statuses mentioned above are toggled off in DataSift, please toggle them on in the **Statuses** page.

## Notes

Call notes made in smrtDialer can be viewed on the Message Board within the Property Record. You'll also see the note on the Activity Log.

## Viewing Integration & Call Events in the Activity Log

Integration events are logged to the activity log within each record.

Property and Phone Status updates will appear within the Activity Log in the property record.

## Call Events and Call Recordings

On the Activity Log within the record, you'll see a history of call events for when an owner was called, and if the call was answered or missed. It the call was recorded, there will be a link to the recording within the call event.

Check out [this episode](https://www.facebook.com/tyleraustinoriginal/videos/6274795379295912?idorvanity=2065562193527983) of our **Ninja Hour** for a full preview of us prospecting LIVE with smrtDialer.

## Troubleshooting

**Error Message when sending records**

If you are seeing an error message stating you haven't configured the integration yet, this means you're missing one or more of the following:

- access to smrtDialer in your smrtPhone account
- setting up Callers in your smrtPhone account
- voicemail drop and/or campaign callback message recordings

**Unable to continue past the setup step when sending records**

Campaign name, numbers, rotating campaign number (at least 1), voicemail and callback message are required for sending. Please enter in all required information.

**Unable to select a Voicemail Drop or Callback Message**

These must be recorded in the **Media Manager** section of your smrtPhone account before sending. Please see smrtPhone's documentation **[Using Recordings in your smrtDialer Campaigns](https://docs.smrtphone.io/en/articles/5356535-using-recordings-in-your-smrtdialer-campaigns)**

**Status shows complete but no phone numbers were sent**

The options you select under the phone type, phone status, and phone tags section determine which phone numbers are sent. If the record has phone numbers, but none were sent through the integration, it means no phone numbers met the criteria you selected when sending.

When selecting multiple phone tags, the same phone number would need to have all phone tags selected.

### Related Trainings

[Setting up smrtPhone Integration](https://intercom.help/reisift/en/articles/7047217-setting-up-smrtphone-integration)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/8863976-integracao-com-smrtdialer)

[View in Spanish here](https://intercom.help/reisift/es/articles/8863976-integracion-de-smrtdialer)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9160571-integrasyon-ng-smrtdialer)
