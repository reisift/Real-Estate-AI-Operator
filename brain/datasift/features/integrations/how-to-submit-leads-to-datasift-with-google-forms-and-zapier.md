---
type: help-article
feature: integrations
updated: 2026-03-30
source: https://intercom.help/reisift/en/articles/5448830-how-to-submit-leads-to-reisift-with-google-forms-and-zapier
---
# How To Submit Leads to REISift with Google Forms and Zapier

DataSift help article, last updated 2026-03-30. [Read it online with pictures](https://intercom.help/reisift/en/articles/5448830-how-to-submit-leads-to-reisift-with-google-forms-and-zapier). If a screen looks different from a step here, trust the screen.

**❗ATTENTION:** Our Support Team can now set up Google Lead Forms to DataSift Zaps for you.

Fill out the integration request form and include your Google account information and Zapier login details. We’ll set everything up and let you know when it’s ready.

If you don't want to share your Google account info, just set up the trigger option as shown below and we can finish out the Action (DataSift listed as REISift in Zapier) step of the zap.

[Integration Request Form](https://forms.clickup.com/9006006868/f/8cctgjm-21554/8A1E89TV3HN1BJIBII)

**Prefer to do it yourself?** No problem! Instructions are below.

[Watch the video](https://www.youtube.com/watch?v=J16_4S6NLbw)

**If you have not integrated your DataSift account with Zapier, check out the[Zapier Integration](https://intercom.help/reisift/en/articles/8117593-zapier-integration)article.**

**Note:** Zapier access is by private invite link located in the article above

## You will need the following tools:

- Google Forms (Free)
- DataSift account
- Zapier

## Creating the Form

Start off on a blank page in Google Chrome. Click on the dots icon on the right side of the page for Google apps and click **Forms.**

You can create a form by clicking **blank** under Start a new form.

For this example we are creating a New Lead form with the following questions: First Name, Last Name, Property Address (required), Property State (required), Property Zip (required), Phone Number (required), Email and Notes. The Notes form field answer type is paragraph, all other answers are short answer.

Tip for the Assign to section so you don't have to retype the email each time: Click on the settings gear at the top right corner. Review the settings and confirm they match the options below:

Once you confirm the settings are correct, **save** and click over to **Responses.**
Then click **View responses in Sheets.**

If you see **Create Spreadsheet** instead of View responses in Sheets, follow the steps below to create a spreadsheet.

Under Select Response Destination, select **Create a new spreadsheet** and name the response. In this example we are creating a form for New Leads so we have named the response New Leads Responses

Click **Create** after naming the spreadsheet. This will save the spreadsheet to your Google drive. You can click view in spreadsheet and this will take you directly to the spreadsheet.

Now that your questions and responses are created, click **send** in the top right corner.

Next click the link icon and you can shorten the URL so it is easier to share.

You can also get a pre-filled link by clicking the 3 dots and prefilled link. This allows you to put your lead manager's email address in the Assign to field so the form will automatically fill in their email address.

## Creating a Zap

Now you will need to create the Zap to send this information directly to your REISift account. Go to Zapier and click **Create Zap**.

### Trigger

After clicking **Create Zap**, search for Google Forms. Under Trigger Event choose **New response in Spreadsheet** and click continue.

Next you’ll choose an account. This will be Google Forms and your email address.

After choosing the account you’ll set up the trigger. Choose the spreadsheet, which will be the name of your Google form, and the worksheet, which will be the name of your response spreadsheet.

Click continue then **test the trigger.**

**Note:** If you have not submitted any responses in Google web form, Zapier will not return any results.

### Action

Under action you’ll search for DataSift (listed as REISift in Zapier) and choose the most recent version (the version with the highest number). For Action Event, select **Create/Update Property.**

Next you’ll choose your DataSift (listed as REISift in Zapier) account and click continue. If you do not see your account here, that means you have not integrated with Zapier. Please see **[Zapier Integration](https://intercom.help/reisift/en/articles/8117593-zapier-integration)** to learn how to integrate.

**Complete the following items in Set up action:**

- Property’s Lists (in this video we use Referral)
- Property’s Street
- Property’s City
- Property’s State
- Postal Code
- Property Status
- Owner First Name
- Owner Last Name
- Phone 1
- Email 1

***Note:** version 1.0.17 of DataSift (listed as REISift) in Zapier has New Lead available to select under Property Status. For previous versions, you will need to select Custom and type in new_lead

**If you are wanting to trigger a sequence by this property status, do not update the property status in this create/update event.**

Instead, click the plus sign under the create/update event and add a new event to Add Status to Property, select the property status and map the property address fields. Then save and test your zap.

Changing the status in a separate event allows the status to be be changed AFTER the property record is created so the sequence can be triggered.

See a **[video example here](https://youtu.be/cw2LIxEB0tM?si=A5RxmS9-RWiX8JMS&t=1620).**

**Optional:** You can also complete the assign to section if you’re wanting to assign to another user in your DataSift account.

Once complete, click **continue** then **test & continue.**

You can verify it is sent to DataSift by going back to your DataSift account and searching the address in your records. Be sure to toggle to incomplete or all records. This record will come through as incomplete data since you do not have the owner's mailing address.

Click **Turn on Zap** to complete.

**Note:** It can take a few minutes for this process to update. If your Zap does not work or there is something that seems off, go to Zapier under Zaps and click the “i” icon to view zap details.

### Related Trainings

[Zapier Integration](https://intercom.help/reisift/en/articles/8117593-zapier-integration)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/5448830-como-enviar-leads-para-o-reisift-com-google-forms-e-zapier)

[View in Spanish here](https://intercom.help/reisift/es/articles/5448830-como-enviar-leads-a-reisift-con-google-forms-y-zapier)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9156941-paano-magpasa-ng-mga-leads-sa-reisift-gamit-ang-google-forms-at-zapier)
