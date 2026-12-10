---
type: help-article
feature: integrations
updated: 2026-03-30
source: https://intercom.help/reisift/en/articles/8117593-zapier-integration
---
# Zapier Integration

DataSift help article, last updated 2026-03-30. [Read it online with pictures](https://intercom.help/reisift/en/articles/8117593-zapier-integration). If a screen looks different from a step here, trust the screen.

**❗ATTENTION:** Our Support Team can now set up Property Leads to DataSift Zaps for you.

**Don’t have a paid Zapier plan?** We can add select lead Zaps to our account—just let us know in the form below.

**Have your own Zapier account?** Fill out the integration request form and include your Zapier login details along with the login for the app you want to connect. We’ll set everything up and let you know when it’s ready.

[Integration Request Form](https://forms.clickup.com/9006006868/f/8cctgjm-21554/8A1E89TV3HN1BJIBII)

**Prefer to do it yourself?** No problem! Instructions are below.

[Watch the video](https://www.loom.com/share/3ee7ef0f763047e7984a663c994ca538)

You can use our Zapier integration to connect your DataSift account with other apps we don’t directly integrate with. It’s available on all plans.

Right now, DataSift works as an **Action** in Zapier—meaning we can receive data from other platforms that support triggers. However, DataSift doesn’t currently send data out through Zapier, so keep that in mind when setting up your workflows.

## Getting Started

To set up the integration you will need an DataSift account and a Zapier account. If you have not created a Zapier account yet, please head over to **[zapier.com](https://zapier.com/)** and create an account.

Next, click here -> **[Zapier Integration Private Invite Link](https://zapier.com/developer/public-invite/112917/02f3e83c8e5d4616059c72b3d3dab42e/)** to accept the private invite.

**Note:** DataSift (listed as REISift in Zapier) is a private app on Zapier, you will need to accept the private invite link in order to set up the integration. Because we are a private app, you won't see DataSift as an option when searching apps that work with Zapier, however we CAN integrate with zapier through the private invite link.

### Creating a Zap

Once you've clicked the **[private invite link,](https://zapier.com/developer/public-invite/112917/8cd155fd1f5e527151998f99a992b531/)** select **Accept invite and build a Zap**.

To get started, select create a **Zap**.

### Trigger

The first step of the Zap is going to be the trigger. The **trigger** is the app or platform you want to send information from. **Search for and select the app.**

Next, select the **Event** (this is what starts the Zap).

### Action

The **Action** is the DataSift (listed as REISift in Zapier) step of the zap. **Search for DataSift (listed as REISift in Zapier)** **and select the latest version of the app.**

Now select the **Event**, or the action that you want to be completed from the trigger.

**Possible Actions:**

| **Event** | **Description** |
|---|---|
| Add Lists to Property | Adds the specified lists to a property. |
| Add Phone Status to Owner's phones | Adds the specified phone status to phones using mailing address |
| Add Phone Status to phones | Adds the specified phone status to phones using phone number only |
| Add Phone Status to Property's phones | Adds the specified phone status to phones using property address |
| Add Phone Tags to Owner's phones | Adds the specified phone tags to phones using mailing address |
| Add Phone Tags to Phones | Adds the specified phone tags to phones using phone number only |
| Add Phone Tags to Property's phones | Adds the specified phone tags to phones using property address |
| Add Status to Property | Adds the specified Property Status to properties. Includes Custom Statuses. |
| Add Tags to Property | Adds the specified lists to a property. |
| Assign user to Property | Assigns the record to the selected team member in your account |
| Create Owner | Creates an Owner Record only using owner information |
| Create/Update Property | Creates a new property or updates an existing property |

When updating Property Status you can select to update to a default property status or a custom property status you have created in your DataSift account.

The New Lead default property status is now available to select on version 1.0.17 of Zapier or later.

If you are using a previous version, you can reconnect to use the new version or select the Custom option under property status and type in **new_lead**

Any Custom Property statuses can be added or updated through the zap by selecting the Custom tab under property status, and typing in the status exactly how it appears in your DataSift account. Zapier will attempt to search the trigger for the status you type. If the status does not exist in the trigger it will return "no results found", next click the link to use the status you typed in:

## Integrating Your Account

After clicking continue, select **Sign In.**

After signing in you'll be prompted to enter in your API Key. Navigate to the **Settings** -> **Integrations** -> **Zapier** section of your DataSift account, and click to copy the **API key.**

**Note:** Clicking the eye icon allows you to view the api key. The blue refresh button generates a new api key. If you generate a new api key you will need to update your API key in Zapier to match.

Next, **paste the API key** in Zapier and click **Yes, Continue to DataSift (listed as REISift in Zapier).**

After clicking continue, you'll finish out the information you're wanting the Zap to update. Each action you select will have required information. Please complete all required fields before continuing.

## Using Sequences with Zapier

**Sequences are looking for a change to happen after the property record is created.** If you are sending new records to your DataSift account with the triggering event from a sequence you created, it will **NOT** trigger the sequence.

The triggering event, whether it be status, tag, list, etc **must** be added after the property record is created.

A workaround for this is to add a separate event to your zap, after the create/update property event. For example, if you are sending new leads to DataSift and set up a sequence to trigger when the property status changes to new lead, do not update the property status in the create/update event. After you've filled in all other information you want to send in the create/update event, click the plus sign and add a new event for **Add Status to Property.**

Changing the status in a separate event allows the status to be be changed AFTER the property record is created so the sequence can be triggered.

**See a [video example here](https://youtu.be/cw2LIxEB0tM?si=A5RxmS9-RWiX8JMS&t=1620).**

## Troubleshooting Errors

If you are seeing errors, you can view more details of the error on the right sidebar of the zap.

**Some common errors include:**

### Authentication Credentials Not Provided

This happens if the API key is not correct, or does not match what's in your DataSift account. To fix, Navigate to the Settings -> Integrations -> Zapier section of your DataSift account, copy the API key and update the API key in Zapier.

### Phone number, address, email, or other information not in the correct format

Check the information being entered or mapped. For Property Street, we are expecting street address only, for emails and phone numbers they will need to be in the correct format. Including letters in the phone number field will cause an error.

### The app returned not found

Adding lists, tags, property status, phone numbers, phone status, phone tags looks for the record to already exist in DataSift. If the record does not exist, the app will return "not found" and will be unable to update. If you are looking to send a new property, use the Create/Update Property action instead.

### The app returned Enter a valid email address.

Check the "Assign to" section in the zap. If you are trying to assign a record to a DataSift user in the zap, you will need to enter the email address associated with their DataSift account and not their name.

### Related Trainings

[How To Submit Leads to REISift with Google Forms and Zapier](https://intercom.help/reisift/en/articles/5448830-how-to-submit-leads-to-reisift-with-google-forms-and-zapier)

[Sending Carrot Leads to REISift with Zapier](https://intercom.help/reisift/en/articles/5437073-sending-carrot-leads-to-reisift-with-zapier)

[Integrating Property Leads PPL Real Estate Leads with REISift](https://intercom.help/reisift/en/articles/9505074-integrating-property-leads-ppl-real-estate-leads-with-reisift)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/8117593-integracao-com-zapier)

[View in Spanish here](https://intercom.help/reisift/es/articles/8117593-integracion-con-zapier)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9160719-integrasyon-ng-zapier)
