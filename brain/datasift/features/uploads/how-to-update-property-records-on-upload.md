---
type: help-article
feature: uploads
updated: 2025-02-28
source: https://intercom.help/reisift/en/articles/8940693-how-to-update-property-records-on-upload
---
# How to Update Property Records on Upload

DataSift help article, last updated 2025-02-28. [Read it online with pictures](https://intercom.help/reisift/en/articles/8940693-how-to-update-property-records-on-upload). If a screen looks different from a step here, trust the screen.

[Watch the video](https://www.loom.com/share/ec54a72b29704a4b98bcdcded026950d)

## Adding New Property Records & Updating Existing

If the csv file contains any NEW property addresses, you'll want to upload using **Add data** and either **Adding properties to a new list not in DataSift yet** (if the list/list name has not been created in your account yet) OR **Uploading to an existing list if the list/list name has already been created.**

Add data will add any new records and update existing records with the new lists, tags, property status, phone numbers, notes, etc.

For more information on adding new records see: **[Uploading New Records](https://intercom.help/reisift/en/articles/8891915-uploading-new-records)**

## Updating Existing Records Only

If all the records in the csv file are already in your DataSift account, for example you exported records, skip traced them, and need to upload the skip tracing results, you'll select **Update Data.**

**Update data does not add new property records to your account.** Any new property addresses included when selecting the Update Data options will be "Not Uploaded". To add new records, select the options under Add Data instead.

When Updating data, you can update by property address, by mailing address or by phone number.

### Updating by Property Address

When updating by property address, the property address columns are required. We will look for an exact match by property address in your account when updating.

When uploading phone numbers by property address, the phone numbers will also be added to any other properties owned by the same owner. To apply the skip tracing status, select a date the records were skip traced. If no date is selected the skip trace status will be "**never"**.

| **Upload Option** | **Example Use Case** | **CSV Columns Required** |
|---|---|---|
| Tagging Existing Properties | General update by property upload option. Can be used to tag properties, add notes to message board, etc. | Property Street Property City Property State Property ZIP Code |
| Updating Property Status | Updating property status based on marketing efforts. Additional property columns and phone numbers can be mapped. | Property Street Property City Property State Property ZIP Code Status |
| Tagging phone numbers by property address | Adding phone tags to phone numbers based on property address | Property Street Property City Property State Property ZIP Code Phone 1 (At least 1 phone number) Phone 1 Tags |
| Upload phone numbers by property address | Uploading phone numbers or skip traced data based on property address | Property Street Property City Property State Property ZIP Code Phone 1 (At least 1 phone number) |
| Upload emails by property address | Uploading contacts email address based on property address | Property Street Property City Property State Property ZIP Code Email (At least one) |

### Updating by Mailing Address

When uploading by mailing address, we look for the mailing address in the csv to match the mailing address in your account in order update. If there are any mailing addresses that are not in your account, a new owner record will be created and can be accessed under the Owner Records page.

When uploading phone numbers by mailing address, the numbers will also be added to any property records associated with that owner's mailing address. To apply the skip tracing status, select a date the records were skip traced. If no date is selected the skip trace status will be "**never"**.

The update by mailing options to do not add property lists, tags, statuses, or make any other updates per property. If you need to tag records or add property status, upload using one of the options under update by property instead.

| **Upload Option** | **Example Use Case** | **CSV Columns Required** |
|---|---|---|
| Tagging phone numbers by mailing address | Adding phone tags to phone numbers based on mailing address | Owner Street Owner City Owner State Owner ZIP Code Phone 1 (At least 1 phone number) Phone 1 Tags |
| Upload phone numbers by mailing address | Uploading phone numbers or skip traced data based on mailing address | Owner Street Owner City Owner State Owner ZIP Code Phone 1 (At least 1 phone number) |
| Upload emails by mailing address | Uploading contacts email address based on mailing address | Owner Street Owner City Owner State Owner ZIP Code Email (At least one) |

Miscellaneous

The options under Misc. allow you to make updates based on phone numbers. These options do not add any lists, tags, property statuses, etc to the property. If you need to make updates to the property, select an update by property address option.

These options require one single column of phone numbers, and a single column of phone type, tags, or status based on the option selected.

| **Upload Option** | **Example Use Case** | **CSV Columns Required** |
|---|---|---|
| Tagging phones by phone numbers | Adding phone tags based on phone numbers. Will add the phone tag to any owner or property records associated with the phone number. | One column of each: Phone Tag 1 Phone Number 1 |
| Remove phone tags by phone numbers | Will remove any phone tags listed in the csv from the phone numbers | One column of each: Phone Tag 1 Phone Number 1 |
| Update phone types by phone numbers | Updates the phone type for any owner or property records associated with the phone number. Acceptable phone types: Landline, Mobile, VoIP, Unknown | One column of each: Phone Type 1 Phone Number 1 |
| Update phone status by phone numbers | Updates the phone status for any owner or property records associated with the phone number. Acceptable phone types: Correct, Wrong, Dead, DNC, Wrong DNC, Correct DNC, No Answer | One column of each: Phone Status 1 Phone Number 1 |

**When uploading using one of the misc. options you will not see any information in the upload breakdown other than total amount of records.** The upload breakdown gives the amount of property or owner records, since phone numbers can be associated with multiple records and no address is required, a count is not shown for new, updated, duplicates or not uploaded. **This does not mean the phone type, status, or tag wasn't updated.**

## Additional Tips

- Select the option that best describes what you're wanting to achieve with your upload. If you do not see the specific update data option here, selecting tagging existing properties can be used as a general "update by property" option.
- Before uploading, double-check your csv and ensure you have all required columns for mapping.
- Don't forget to select when and where the records were skip traced if uploading skip traced data.
- Some skip tracing providers change the formatting of the property address. If you're seeing not uploaded records and all records should exist in your account, try re-uploading and selecting Uploading phone numbers by mailing address to match by mailing instead of property address.
- **[Not Uploaded Records:](https://intercom.help/reisift/en/articles/5192915-why-are-there-not-uploaded-records)** Update data does not add new property addresses. If there are any new records in the csv, upload using Add data and add to a new or existing list instead.
- The options under Update Data do not fill in or replace mailing addresses. If you need to fill in missing mailing addresses or change the mailing address for existing records, select **Add data** -> **Swapping owners of existing property**. For more information see: **[Explaining the Swap Owners Upload Option](https://intercom.help/reisift/en/articles/6145784-explaining-the-swap-owners-upload-option)**

### Related Trainings

[Uploading New Records](https://intercom.help/reisift/en/articles/8891915-uploading-new-records)

[Uploading a List with Phone Numbers](https://intercom.help/reisift/en/articles/5757563-uploading-a-list-with-phone-numbers)

[Explaining the Swap Owners Upload Option](https://intercom.help/reisift/en/articles/6145784-explaining-the-swap-owners-upload-option)

[Why are there "Not Uploaded" Records](https://intercom.help/reisift/en/articles/5192915-why-are-there-not-uploaded-records)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/8940693-como-atualizar-registros-de-propriedade-ao-fazer-upload)

[View in Spanish here](https://intercom.help/reisift/es/articles/8940693-como-actualizar-registros-de-propiedades-al-subir)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9125855-paano-i-update-ang-mga-rekord-ng-ari-arian-sa-pag-upload)
