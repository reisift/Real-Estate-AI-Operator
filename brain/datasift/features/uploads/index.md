---
type: feature
see_when:
  - upload
  - uploads
  - csv
  - not uploaded
  - failed upload
  - map columns
  - mapping
---
# Uploads

Map: [[datasift/features/index]]

How a list from the county, a vendor or your dialer gets into DataSift. The file has to be a CSV.

## Add or update?
- **Add Data** when the file might hold new addresses. It also updates the ones you already have.
- **Update Data** when every address is already in your account. It never adds one.

## What you need
Owner first and last name in separate columns, mailing address, and property address. Missing a value? Keep the column and leave it blank. The record comes in as incomplete and you can fix it later.

## Steps
Upload File > Add or Update > choose a list > add tags > upload > map the columns > **review** > finish. Watch it in Activity > Upload.

## Good to know
- Read the mapping on the review screen. A column of names dropped into Tags is a long cleanup.
- Name the list for the reason the owner might sell, and tag where and when you got it.
- Only new addresses use property usage. Updating your own records is free.
- If rows say **Not Uploaded**, open the breakdown. Usually it's a missing field or the usage limit.
- Create a custom status **before** you upload records with it, or they come in with no status.
- The address is already in the account? Do not assume the owner name in the file should replace Owner 1. Answer from [[datasift/features/owners-and-phonebook/owner-already-on-the-property]].

## For the AI team
There is no upload action. A finished or failed file shows on `activity` (`GET /api/internal/activity/`). One new address by hand is `add-property`. A property already in the account goes through `owner-current` before any owner change. Adding from SiftMap is `add-from-map`, and it spends usage.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/uploads/failed-upload-status-explained|Failed Upload Status Explained]]
- [[datasift/features/uploads/why-are-there-not-uploaded-records|Why are there "Not Uploaded" Records]]
- [[datasift/features/uploads/how-to-prepare-your-files-for-uploading|How to Prepare Your Files for Uploading]]
- [[datasift/features/uploads/uploading-a-list-with-phone-numbers|Uploading a List with Phone Numbers]]
- [[datasift/features/uploads/difference-between-update-data-and-add-data|Difference between Update Data and Add Data]]
- [[datasift/features/uploads/mapping-step-how-to-map-csv|Mapping Step: How to map .csv]]
- [[datasift/features/uploads/review-step-always-review-your-upload-before-clicking-submit|Review Step: Always review your upload before clicking submit]]
- [[datasift/features/uploads/setup-step-answering-the-lets-stay-organized-questions-on-upload|Setup Step: Answering the "Lets stay Organized" Questions on Upload]]
- [[datasift/features/uploads/tags-step-how-auto-tags-custom-tag-and-mapping-tags-column-works|Tags Step: How Auto Tags, Custom Tag, and Mapping Tags Column Works]]
- [[datasift/features/uploads/uploading-step-how-to-upload-a-csv|Uploading Step: How to upload a .csv]]
- [[datasift/features/uploads/explaining-the-swap-owners-upload-option|Explaining the Swap Owners Upload Option]]
- [[datasift/features/uploads/how-to-update-property-records-on-upload|How to Update Property Records on Upload]]
- [[datasift/features/uploads/how-to-upload-multiple-owners|How to Upload Multiple Owners]]
- [[datasift/features/uploads/how-to-upload-probate-records|How to Upload Probate Records]]
- [[datasift/features/uploads/uploading-new-records|Uploading New Records]]
- [[datasift/features/uploads/auto-enriching-records-on-upload|Auto-Enriching Records on Upload]]
- [[datasift/features/uploads/how-to-upload-call-status-dispositions-from-your-dialer-to-datasift|How to Upload Call Status Dispositions from Your Dialer to DataSift]]
<!-- end help articles -->
