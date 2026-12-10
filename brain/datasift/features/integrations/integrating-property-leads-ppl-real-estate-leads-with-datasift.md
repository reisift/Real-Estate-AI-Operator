---
type: help-article
feature: integrations
updated: 2026-03-30
source: https://intercom.help/reisift/en/articles/9505074-integrating-property-leads-ppl-real-estate-leads-with-reisift
---
# Integrating Property Leads PPL Real Estate Leads with REISift

DataSift help article, last updated 2026-03-30. [Read it online with pictures](https://intercom.help/reisift/en/articles/9505074-integrating-property-leads-ppl-real-estate-leads-with-reisift). If a screen looks different from a step here, trust the screen.

**❗ATTENTION:** Our Support Team can now set up Property Leads to DataSift Zaps for you.

**Don’t have a paid Zapier plan?** We can add the Zap to our account—just let us know in the form below.

**Have your own Zapier account?** Fill out the integration request form and include your Carrot and Zapier login details. We’ll set everything up and let you know when it’s ready.

[Integration Request Form](https://forms.clickup.com/9006006868/f/8cctgjm-21554/8A1E89TV3HN1BJIBII)

**Prefer to do it yourself?** No problem! Instructions are below.
***Note**: You’ll need a paid Zapier plan—Property Leads uses webhooks, which aren’t available on Zapier’s free tier.

[Watch the video](https://www.loom.com/share/81dcbc51d59846bc867d4d7de42239bf)

## You will need the following tools:

- DataSift Account
- Property Leads Account
- Zapier (paid plan)

## Connecting your DataSift Account with Zapier

**If you have not connected your DataSift account with Zapier please follow the steps listed in this article: [Zapier Integration](https://intercom.help/reisift/en/articles/8117593-zapier-integration)**

***Note:** **DataSift (listed as REISift in Zapier)** **access to Zapier is by private invite link,** the invite link is located in the article above.

## Creating the Property Leads Zap

Select **Create New Zap.**

### Setting up the Trigger

The **trigger** is the step that starts the automation. This will be the Property Leads step of the zap.

Click **trigger** and type or select **Webhooks by Zapier.**

Under Event, select **Catch Hook.**

Click continue, then select continue again. This will generate a webhook or url. Click Copy and copy the webhook url.

In your Property Leads account, Navigate to **My Territories** and select **Add Webhook.**

Paste the webhook url you copied from Zapier., then select **Send Test Lead**.

Go back to your Zapier account and the zap you're creating, and click **Test Trigger**.
You should see information from an example record populate in the trigger step of the zap.

Click **Continue with selected record**.

### Setting Up the Action

After continuing with the selected record, type **REISift** in the searchbar and select it.

**Note**: We occasionally release updates to Zapier so the version you see may be later than 1.0.16

Under the Action step, select Create/Update property as the event.

Next, click **continue** then select **Choose Account** and select your DataSift (listed as REISift in Zapier) account. Click **continue.**

Under Property Lists, enter in the name of the List you created in DataSift for your Property Leads records.

Under Property Notes, add all additional info, for example, how long have you owned the property. To add, first type out the name of the field, then select the field from the search:

From the search field, the "how long have you owned the property" is not going to appear, only the answer will appear so you will need to type out the question, and use the field from the search that populates the answer.

**We recommend adding a dash after each answer:**

Next, map each address field: property address, city, state, and postal code/zip code.

Under Assign to you can enter in a specific user's email to assign the property record to.

**If you are assigning the record you must enter in the users email address. If you enter in a name instead you will receive an error.**

Next, map the owner's first and last name, phone number, phone type = unknown, phone status = correct, and email if available.

Under Property Status select **New Lead**

***Note** version 1.0.17 of DataSift (listed as REISift) in Zapier has New Lead available to select under Property Status. For previous versions, you will need to select Custom and type in new_lead

**If you are wanting to trigger a sequence by this property status, do not update the property status in this create/update event.**

Instead, click the plus sign under the create/update event and add a new event to Add Status to Property, select the property status and map the property address fields. Then save and test your zap.

Changing the status in a separate event allows the status to be be changed AFTER the property record is created so the sequence can be triggered.

**See a [video example here](https://youtu.be/cw2LIxEB0tM?si=A5RxmS9-RWiX8JMS&t=1620).**

Click continue and test the zap.

In your DataSift account, navigate to the records page and search for the test address. Be sure to select the ALL tab when searching. This record will most likely be missing the mailing address and will be located under the incomplete or all tab.

### Related Trainings

[Zapier Integration](https://intercom.help/reisift/en/articles/8117593-zapier-integration)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/9505074-integrando-leads-de-propriedades-ppl-real-estate-leads-com-reisift)

[View in Spanish here](https://intercom.help/reisift/es/articles/9505074-integracion-de-property-leads-ppl-real-estate-leads-con-reisift)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9529420-pag-integrate-ng-property-leads-ppl-real-estate-leads-sa-reisift)
