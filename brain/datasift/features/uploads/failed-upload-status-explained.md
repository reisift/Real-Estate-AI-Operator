---
type: help-article
feature: uploads
updated: 2025-02-27
source: https://intercom.help/reisift/en/articles/6110158-failed-upload-status-explained
---
# Failed Upload Status Explained

DataSift help article, last updated 2025-02-27. [Read it online with pictures](https://intercom.help/reisift/en/articles/6110158-failed-upload-status-explained). If a screen looks different from a step here, trust the screen.

In this article we discuss what can cause an upload to fail and how to troubleshoot so you can upload your file successfully.

[Watch the video](https://www.loom.com/share/d1580344a1034379b89985a37966fbb8)

## Checking the Status of an Upload

You can check the status of your upload by going to the **Activity -> Upload** section of your account.

An upload status will be listed as **enqueued** (waiting to be processed), **processing**, **complete**, or **failed.**

## What Causes Failed Uploads?

There are data requirements for each field you can upload and map to in DataSift. When an upload fails, it is usually due to one or more columns in the csv not meeting the data requirements for the field you are mapping to.

**Examples:** Including letters or special characters in a value field, having the date in the wrong format, or exceeding the character limit for a field.

You can view a full list of the data requirements and acceptable formats in this article:
**[How to Prepare Your Files for Uploading](https://intercom.help/reisift/en/articles/8121323-how-to-prepare-your-files-for-uploading)**

To troubleshoot your failed uploads, check the columns you're mapping in DataSift with our data requirements and make sure the data is formatted correctly. Once you correct the csv, reupload and your file should upload successfully.

## Failed upload due to date formats

**Mapping date columns and seeing failed uploads?** Edit the dates and use one of the acceptable formats shown below.

**Valid Date Formats:**

- MM-DD-YYYY
- MM/DD/YYYY
- YYYY-MM-DD
- YYYY/MM/DD

## Failed Upload due to Invalid Values or Amounts

**Mapping a tax delinquent value, estimated value, last sales price, or other amount/value column?** Include only numbers in these columns. Including letters or special characters in value fields can cause the upload to fail.

**Valid Value Formats:**

- Type: Decimal
- Max Digits: 20

## Failed Upload due to Exceeding the Character Limit

Some fields have character limits. Exceeding the character limit can cause an upload to fail. **This happens most frequently when uploading and mapping mortgage type.**

Some data providers include a long description for Fannie Mae/Freddie Mac mortgage types, similar to the screenshot below:

The mortgage type field has a character limit of 128 characters. Including notes or long descriptions for the mortgage/loan type and exceeding the character limit will cause an upload to fail.

If your csv file contains a description similar to the one above, remove the long description after Freddie Mac and reupload your file. It should upload successfully.

**Need more help?** Check each column your mapping and confirm it matches the data requirements listed here -> **[How to Prepare Your Files for Uploading](https://intercom.help/reisift/en/articles/8121323-how-to-prepare-your-files-for-uploading)**

If your upload still fails, message support from within your DataSift account by clicking the arrow next to your name at the top right of the page and **Talk to Us.**

### Related Trainings

[How to Prepare Your Files for Uploading](https://intercom.help/reisift/en/articles/8121323-how-to-prepare-your-files-for-uploading)
[Uploading a List with Phone Numbers](https://intercom.help/reisift/en/articles/5757563-uploading-a-list-with-phone-numbers)
[Why are there "Not Uploaded" Records](https://intercom.help/reisift/en/articles/5192915-why-are-there-not-uploaded-records)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/6110158-status-de-upload-falhado-explicado)

[View in Spanish here](https://intercom.help/reisift/es/articles/6110158-estado-de-carga-fallida-explicado)

[View in Tagalog here](https://intercom.help/reisift/en/articles/9166929-pagpapaliwanag-sa-hindi-tagumpay-na-katayuan-ng-pag-upload)
