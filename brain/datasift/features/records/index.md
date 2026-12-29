---
type: feature
see_when:
  - records page
  - add a record
  - add a property
  - delete records
  - export
  - auto update
  - bulk update
  - incomplete
  - clean records
  - enrich
---
# Records

Map: [[datasift/features/index]]

Every property is a record, and every record belongs to an owner. The Records page is where most daily work happens.

## Getting properties in
Add from SiftMap, upload a CSV, or add one by hand. New uploads are filled in with property and owner details for you.

## Keeping them right
- **Auto Update** refreshes details, lists and scores on records you already have. It's off until you turn it on in Settings > Auto Update. The Updates tab on the Records page shows what changed.
- **Clean or incomplete.** Clean records have a full owner name and mailing address. Incomplete ones are often trusts and companies. Few people work those, so they are worth a look.
- **Attempts.** Calls, texts and mail are counted on the record. You can update the counts in bulk.
- **Exhausted** means every number has been tried and none reach the owner. Next: skip trace again, send mail, or research the family.

## Getting them out
Select records and export, or put a weekly or monthly export on a saved filter. Files land in Activity > Downloads.

## For the AI team
The Records page is the account. Diggs `datasift-record-lookup` finds one address. Everyone else uses `datasift_account`.

`record`, `find-record`, `records`, and `record-count` read `/api/internal/property/` (`autocomplete/` for a typed address, `POST` with a GET override for a filter). Account questions use Records filters. Read `record-filter-keys` before building one. Keys: `reference/records-filters.md`. SiftMap `in_my_account_mode` and Sold Properties `in_my_records` only flag market rows already in the account. `add-property` is `POST /api/internal/property/` and can spend one usage when the address is new. `record-notes` is `/message/`. `record-log` is `/logs/`. `record-fields` is `/custom-field/`. `record-documents` is `/document/`. `record-cards` is `/api/internal/siftline/property/{uuid}/card/`. Deletes are `DELETE /api/internal/property/{uuid}/`. Show the exact list and count, and get a clear yes first. There is no CSV upload and no export action. Whether an upload or export finished is `activity`.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/records/adding-new-property-records|Adding New Property Records]]
- [[datasift/features/records/enriching-records|Enriching Records]]
- [[datasift/features/records/how-to-search-for-records-in-your-datasift-account|How to Search for Records in Your DataSift Account]]
- [[datasift/features/records/assigning-records-to-a-user|Assigning Records to a User]]
- [[datasift/features/records/deleting-entire-records-or-prospects-from-your-datasift-account|Deleting entire Records or Prospects from your DataSift Account]]
- [[datasift/features/records/how-to-bulk-update-call-direct-mail-rvm-sms-attempts|How to Bulk Update Call, Direct Mail, RVM & SMS Attempts]]
- [[datasift/features/records/how-to-export-all-selected-records|How to Export all selected records]]
- [[datasift/features/records/how-to-schedule-automatic-exports|How To: Schedule Automatic Exports]]
- [[datasift/features/records/clean-vs-incomplete-data|Clean vs. Incomplete Data]]
- [[datasift/features/records/how-to-fix-an-unorganized-account-real-account-cleanup|How to Fix an Unorganized Account - Real Account Cleanup]]
- [[datasift/features/records/auto-updates-keep-your-records-current-automatically|Auto-Updates: Keep Your Records Current, Automatically]]
- [[datasift/features/records/exhausted-records-from-marketing-money|Exhausted Records from Marketing? MONEY!]]
<!-- end help articles -->
