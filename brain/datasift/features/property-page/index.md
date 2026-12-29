---
type: feature
see_when:
  - property page
  - property details
  - owner details
  - message board
  - activity log
  - custom field
  - custom fields
  - phone status
  - primary phone
  - property temperature
---
# Property page

Map: [[datasift/features/index]]

Open a record and you see everything known about that property in one place. Click the owner's name for the owner's page, which lists everything else they own.

- **Offers and deals.** Log each offer with the amount, status and notes. A signed one becomes a deal. See [[datasift/acquisitions]].
- **Phone statuses.** Correct, Wrong, No Answer, Dead, or DNC. Star the best number to make it Primary.
- **Message Board.** Notes for your team, and where AI agents post what they found. AI pull: `datasift_account` → `record-notes` ([[datasift/account-actions]]).
- **Activity Log.** Every call, task, status and change. Read it before you call a seller back. AI pull: `datasift_account` → `record-log` ([[datasift/account-actions]]).
- **Custom fields.** Your own questions and answers. New accounts come with 75 in seven groups, starting with the qualifying questions.
- **Files.** Photos, contracts, anything about the property.

## Good to know
- Phone statuses are the most useful thing a caller can record. They keep you from paying to reach the same wrong number twice.
- Write a custom field as the question your team asks, such as "When do they want to sell?" Then you can filter by the answer.

## For the AI team
This is the page a caller has open. `record` is the page. `record-notes` is the message board (`/message/`). `record-log` is the activity log (`/logs/`). `record-fields` and `set-record-fields` are custom fields. `record-documents` is Files. `deals` and `create-deal` are the deal. `record-tasks` is the next task. `set-status` and `set-hotness` are the status and the temperature. Writes preview first.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/property-page/activity-log-overview|Activity Log Overview]]
- [[datasift/features/property-page/deals-overview|Deals Overview]]
- [[datasift/features/property-page/message-board-explained|Message Board Explained]]
- [[datasift/features/property-page/phone-status-overview|Phone Status Overview]]
- [[datasift/features/property-page/property-details-vs-owner-details|Property Details vs Owner Details]]
- [[datasift/features/property-page/property-temperature-explained|Property Temperature Explained]]
- [[datasift/features/property-page/tracking-offers-in-datasift|Tracking Offers in DataSift]]
- [[datasift/features/property-page/uploading-property-files-within-a-record|Uploading Property Files within a Record]]
- [[datasift/features/property-page/setting-a-primary-phone-number|Setting a Primary Phone Number]]
- [[datasift/features/property-page/custom-fields-overview|Custom Fields Overview]]
<!-- end help articles -->
