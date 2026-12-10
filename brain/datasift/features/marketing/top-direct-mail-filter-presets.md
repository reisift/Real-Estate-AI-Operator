---
type: help-article
feature: marketing
updated: 2025-03-11
source: https://intercom.help/reisift/en/articles/10324372-top-direct-mail-filter-presets
---
# Top Direct Mail Filter Presets

DataSift help article, last updated 2025-03-11. [Read it online with pictures](https://intercom.help/reisift/en/articles/10324372-top-direct-mail-filter-presets). If a screen looks different from a step here, trust the screen.

**What's changed since:** The fuller version is Creating Marketing Filters: Direct Mail, in this folder.

We have an amazing **[Direct Mail](https://intercom.help/reisift/en/articles/9953856-creating-and-sending-direct-mail-campaigns)** feature where you can fully customize your direct mail pieces. In this article, we're going to show you how to find prospects you have not reached yet so you can send direct mail and generate inbound leads, and how to follow up with leads and not interested's using direct mail marketing.

## What Are Filter Presets?

**Filter presets** are pre-saved sets of filter criteria that allow you to quickly apply specific conditions to your records without manually setting them each time. If you’re new to this, check out our **[Creating Custom Filter Presets](https://intercom.help/reisift/en/articles/5942095-creating-custom-filter-presets)** and **[Creating Filter Preset Folders](https://intercom.help/reisift/en/articles/5942095-creating-custom-filter-presets#h_6b9c1a7f9d)** for step-by-step instructions.

**Skip to:**
Generating Leads

Following Up with Leads

Following Up with Not Interested's

## Top 4 Direct Mail Filter Presets for Generating Direct Mail Leads

Set up these 4 custom filter presets to easily filter and send mail.

[Watch the video](https://www.loom.com/share/5891cc84035744809d8f02f34548e172)

## 1. Skipped No Numbers -> Send Mail

This preset targets records that have been skip traced but did not yield phone numbers. Here’s how to set it up:

- **Property Status:** Exclude property statuses. This helps exclude any records you may have already reached.
- **Direct Mail Attempts:** 0 (Records that have not been mailed yet.)
- **Last Mail Status:** Exclude **Returned** and **Undeliverable** statuses.
- **Add Params & Others Filter bock:**
  - Select Numbers -> No
  - Skip Traced -> Yes
  - Vacant Mailing -> No (excludes records with vacant mailing addresses as flagged by USPS)

Use this filter weekly or monthly to identify records that you’ve skip traced but didn't receive any phone number results for.

## 2. No Contact -> Send Mail

This preset identifies records you’ve called or texted multiple times without making contact. To set it up:

- **Property Status:** Exclude all property statuses.
- **Direct Mail Attempts:** 0
- **Marketing Filters:** Customize based on your marketing efforts. For example:
  - Call Attempts: 5
  - SMS Attempts: 3

Adjust these numbers based on your specific marketing cadence.

- **Last Mail Status:** Exclude **Returned** and **Undeliverable** statuses.
- **Params & Others**
  - Vacant Mailing -> No

Apply this filter weekly or monthly to send mail to records you’ve reached out to but haven’t contacted.

## 3. No Good Numbers -> Mail

This preset is ideal for records where all phone numbers are either wrong, dead, or DNC. Here’s how to set it up:

- **Phone Status Combination:** All phone numbers are **Wrong**, **Dead**, and **DNC**.
- **Property Status:** Exclude all property statuses.
- **Direct Mail Attempts:** 0
- **Last Mail Status:** Exclude **Returned** and **Undeliverable** statuses.
- **Params & Others**
  - Vacant Mailing -> No

Use this filter for records where you are not able to reach by phone, but direct mail remains an option.

## 4. Monthly Mail Rehash

This preset focuses on re-engaging records you’ve mailed before but haven’t received a response from. Configure it as follows:

- **Property Status:** Exclude all property statuses.
- **Direct Mail Attempts:** At least 1 (Set a maximum, e.g., 6 or 12, if desired.)
- **Last Direct Mail Date:** Use the **Prior to** option to select records last mailed over a month ago.
- **Last Mail Status:** Exclude **Returned** and **Undeliverable** statuses.
- **Params & Others**
  - Vacant Mailing -> No

Apply this filter monthly to send follow-up mail to prospects who haven’t responded yet.

## Filter Presets for Following Up with Leads & Not Interested's

These filter presets focus on Leads and Not Interesteds so that you have another marketing channel to stay omnipresent and top of mind so when an owner is ready to sell, it is you they are thinking of.

## 1. Leads Not Mailed

Use this filter to identify leads that have never been mailed before, ensuring your first direct mail attempt reaches new prospects. Here's how to set it up:

- **Property Status:** Include Lead Statuses: **New Lead, Cold Lead, Warm Lead, Hot Lead,** and **No Contact New Lead.**
  - If you would like to target only specific groups, you can select only **Cold Lead** and **Warm Lead.**
- **Direct Mail Attempts:** min and max of 0
- **Params & Others**
  - Vacant Mailing -> No

## 2. Leads Mailed Monthly (or Quarterly)

Follow up regularly with leads you've mailed before. Here's how to set this up:

- **Property Status:** Include the Lead statuses you want to mail again.
- **Last Direct Mail Date:** Use the **Prior to** option to select records last mailed **more than one month ago.**
- **Last Mail Status:** Exclude **Returned** and **Undeliverable** statuses.
- **Params & Others**
  - Vacant Mailing -> No

## 3. Not Interested, Not Mailed Yet

This filter helps you reach out to "Not Interested" leads who have never been mailed before:

- **Property Status:** Include **Not Interested**
- **Direct Mail Attempts:** min and max of 0
- **Params & Others**
  - Vacant Mailing -> No

## 4. Not Interested, Mailed Quarterly

Stay top of mind with "Not Interested" leads by following up quarterly. Here's how:

- **Property Status:** Include **Not Interested**
- **Last Direct Mail Date:** Use the **Prior to** option to select records last mailed **more than a quarter ago.**
- **Direct Mail Attempts:** Optional, can set minimum to 1 and leave max blank or include a cap of 6 - 12 or however many attempts you'd like to stop mailing at.
- **Params & Others**
  - Vacant Mailing -> No

### Why Follow Up with "Not Interested" Leads?

Circumstances change—property owners who weren't ready to sell may change their minds due to personal or market shifts. Regular follow-ups ensure that when they're ready, your business is the one they remember.

## What's Next?

Now that you know who to mail, be sure to check out our article for Creating Mailers and setting up Campaigns: **[Creating and Sending Direct Mail Campaigns](https://intercom.help/reisift/en/articles/9953856-creating-and-sending-direct-mail-campaigns)**

### Related Trainings

[Creating Custom Filter Presets](https://intercom.help/reisift/en/articles/5942095-creating-custom-filter-presets)

[Creating and Sending Direct Mail Campaigns](https://intercom.help/reisift/en/articles/9953856-creating-and-sending-direct-mail-campaigns)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/10324372-principais-predefinicoes-de-filtros-para-mala-direta)

[View in Spanish here](https://intercom.help/reisift/es/articles/10324372-principales-preajustes-de-filtros-para-correo-directo)

[View in Tagalog here](https://intercom.help/reisift/en/articles/10336403-mga-nangungunang-direct-mail-filter-presets)
