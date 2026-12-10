---
type: help-article
feature: integrations
updated: 2026-03-30
source: https://intercom.help/reisift/en/articles/7026270-setting-up-inbound-launch-control-integration
---
# Setting up Inbound Launch Control Integration

DataSift help article, last updated 2026-03-30. [Read it online with pictures](https://intercom.help/reisift/en/articles/7026270-setting-up-inbound-launch-control-integration). If a screen looks different from a step here, trust the screen.

**The inbound Launch Control integration is available for all Business, Expert and AI Plan users!**

**Please note:** The **Outbound integration** is not available yet but may be an option in a future release.

**Don't have a Launch Control account yet? Sign up here: [Launch Control](https://launchcontrol.us?ref=tyler44)**

**❗ATTENTION:** Our Support Team can set up the DataSift + Launch Control Integration for you. Just fill out the integration request form linked below and include your Launch Control login details.

[Integration Request Form](https://forms.clickup.com/9006006868/f/8cctgjm-21554/8A1E89TV3HN1BJIBII)

**Prefer to do it yourself?** No problem! Instructions are below

## Installing the Integration

[Watch the video](https://www.loom.com/share/d14750edf1eb468d8c6da871f9458829)

To install the integration, navigate to **Settings** -> **Integrations** -> **Launch Control** in your DataSift account. Copy the **Data In API Key.**

Next, go to **Settings** -> **Integrations** -> **DataSift** (listed as DataSift) in your Launch Control account and select **Connect**. Paste the API key from DataSift.

## How it works

Selecting the disposition, or the post call options and tags in Launch Control sends information back to DataSift, updating the property and/or phone status for each record. For the record to update through this integration, the property record and phone numbers needs to exist in both DataSift and Launch Control.

Below are the post call options and tags Launch Control, and the information that will be updated in DataSift once they are selected.

**Note:** Clicking only Verified will update the phone status only to Correct.

| **Launch Control** | **DataSift** |
|---|---|
| Verified | Phone Status = Correct |
| Verified & DNC | Phone Status = Correct DNC |
| Wrong | Phone Status = Wrong |
| DNC & Wrong | Phone Status = Wrong DNC |
| DNC | Phone Status = DNC |
| Verified + Not Interested | Property Status = Not Interested Phone Status = Correct |
| Verified + New Lead tag | Property Status = New Lead Phone Status = Correct |
| Verified + Sold tag | Property Status = Sold Phone Status = Correct |
| Verified + Listed tag | Property Status = Listed Phone Status = Correct |
| Verified + New Buyer tag | Property Status = New Buyer Phone Status = Correct |
| Verified + Follow Up Later tag | Property Status = Follow Up Phone Status = Correct |

**New Buyer** is a custom status in DataSift and will need to be created from the Statuses page in order to update to these statuses in DataSift.

**New Lead** is now a default status for all DataSift accounts. If you have a separate custom status for New Lead, please move any properties to the default New Lead status, and delete the custom New Lead status.

**New Lead, Listed**, **New Buyer**, and **Follow Up** **Later** tags in Launch Control are custom tags. Please see **[Launch Control - How to Use Tags](https://www.youtube.com/watch?v=Wvwxhe9Apjw)** for more help on creating custom tags in your Launch Control account.

Each default property status in DataSift listed above will need to be toggled to Active in order for the status to update.

**Please Note:** Hot, Warm, Nurture, and Drip options in Launch Control are not included in the integration at this time. These options will not update records in DataSift.

Launch Control automatically marks prospects as DNC or Wrong Number and the update is sent to DataSift. If Launch Control does not recognize it, you can also select Wrong Number or DNC yourself.

Verified, Wrong Number, and DNC can be selected within the the message here.

**Tags** can be added from within the inbox:

Selecting Verified and Not Interested updates the Property Status to Not Interested and the Phone status to Correct

All events are logged within the Activity log in DataSift:

For more resources on how to get started in launch Control, please visit the[**Launch Control YouTube channel**](https://www.youtube.com/channel/UC0WRxi6HSTnNMFIUbxp1Z-Q) or **[Launch Control Help Center](https://help.launchcontrol.us/en/)**for additional content.

### Related Trainings

[Custom Statuses Overview](https://intercom.help/reisift/en/articles/6167825-custom-statuses-overview)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/7026270-configurando-a-integracao-de-controle-de-lancamento-de-entrada)

[View in Spanish here](https://intercom.help/reisift/es/articles/7026270-configuracion-de-la-integracion-de-entrada-de-launch-control)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9160446-pag-setup-ng-integrasyon-ng-inbound-launch-control)
