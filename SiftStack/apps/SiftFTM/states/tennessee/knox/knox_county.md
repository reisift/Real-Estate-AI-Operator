# Knox County, Tennessee

Knoxville is the city. This folder is the county. Append a fact when a pull teaches one. Do not paste a petition, a name from a case, or a download. Rules that are true for every county stay in [`../../../../../../guides/COUNTY_EDGE_CASES.md`](../../../../../../guides/COUNTY_EDGE_CASES.md).

Each niche is one script in this folder. They import each other by filename. `_setup.py` puts this folder and `src/` on the path. `src/ftm_staging.py` holds a feed until the join uploads it. `knox_tax.py` is the county tax roll. The running lien ledger stays in the scratch folder. `states/keep.py` does not delete it.

## Niches

| Niche | Script | What it reads |
|---|---|---|
| Liens | `knox_liens_daily.py`, with `knox_lien_index.py`, `knox_lien_resolve.py`, `knox_lien_releases.py` | Register of Deeds, then the tax roll |
| Tax sale | `knox_tax_sale.py` | Trustee PDFs, then the tax roll by parcel id |
| Evictions | `knox_evictions.py` | Civil daily docket PDF |
| Condemnations | `knox_condemnations.py` | Better Building Board and Public Officer agendas |
| Substitute trustee | `knox_appointments.py` | Register of Deeds, then the deed of trust |
| Upload join | `knox_ftm_pull.py` | The old combined upload. It reads every niche's scratch and writes them in one run. A new list does not go here. That list's own script calls `src/account_save.py` |

`knox_rod.py` is the Register of Deeds session. Liens and substitute-trustee appointments both use it. It is not its own list.

## Where a kept row lands

`knox_ftm_pull.py` shapes the rows. `src/account_save.py` writes them, the same way it will for any county. A street already in the account gets the list, the tags, the note, and the fields below. The owner is left alone. A street that is not in the account is created, and the same fields are written after the create. The owner check (Owner 1 and the other deed names) is not run here yet.

| Notice | List | When it is in the join |
|---|---|---|
| Lien | Liens | Every county run, from `knox_lien_parcels.json` |
| Condemnation | Condemned | Every county run, from the agenda scratch |
| Probate notice | Probate | Only when `probate_pe.json` is already in the scratch folder |
| Public sale or court order | Public Sale or Court Order | From the tnpublicnotice scratch. A trustee or foreclosure notice is dropped as a duplicate of the foreclosure feed |
| Substitute trustee | Substitute Trustee | Only when the appointments stage is in the same run |
| County tax sale report | Tax Sale | Only when the tax sale report stage is in the same run. The trustee PDF pull prepares it. It is not in the daily join by itself |
| Code violation file | Code Violation | Only when that stage is in the same run |

Evictions and trustee deeds are still in the folder. The join does not load them.

A release rewrites the lien figures on the record that already has them, through the same client. It does not create a property.

## Niche fields

The lists every county uses are [`../../../src/county_lists.md`](../../../src/county_lists.md): the tags, the message-board lines, and the custom fields. [`knox_fields.md`](knox_fields.md) only adds a tag, a line, or a field that is true of Knox. The save reads both. A missing group is created, then any field that list needs and does not already have. A tag already on the row is kept. The board is one line per fact, then any longer note the county script wrote.

Adding the property fills the core details: beds, baths, lot size, living sqft, year built, structure, estimated value, last sale, equity percentage, and the parcel id. Those columns can sit on the CSV. They are not written.

The filing facts still go on the property: tax auction date, foreclosure date, probate open date, and the personal representative.

Phone and email columns are empty until a skip trace, and this pull does not skip trace. Upside Down rows are written to their own CSV and are not saved.

## Probate

- Knox County probate is Chancery Court, Clerk & Master. That office publishes no online case index. On-site inspection or a mailed records request is the court file.
- `knoxpjcourt.com` is Knox County, Ohio (Mount Vernon). It is not this county. Do not search it for a Tennessee estate.
- The online route to a Tennessee probate is the notice to creditors on tnpublicnotice.com. `load_probate` in `knox_ftm_pull.py` stays empty unless a `probate_pe.json` file is already in the scratch folder.

## Register of Deeds

- Paid subscription. The health check names the renewal page as `paxsub.knoxrod.org`, Subscription tab.
- Lien types used by the pull: general lien (LEN), state tax lien (STL), federal tax lien (FTL), release of lien (RESL), release of state tax lien (RSTL).
- A second stage in the same process replays the session that is already open. It does not log in again.
- The appointment of substitute trustee is a different document type from the lien types. The index row names the lender and the trustee. It does not name the borrower. The borrower is the grantor on the deed of trust that appointment cites. Matching the lender or the trustee to a house uploads the wrong owner.
- Blount County has no online recorder. This subscription is Knox only.

## Tax sale

- The list is https://trustee.knoxcounty.org/services/tax-sale
- The PDF prints the address and the owner on the same line. Read parcel ids, then ask the county tax roll for the address. Do not split that line by eye.
- The Trustee menu links site-wide forms on every page. Those are not tax sale documents.
- This niche prepares the tax sale report. The join loads it only when that stage is in the same run.

## Liens

- The debtor is the grantor. The creditor is the grantee.
- Parcel match is the county tax site `knox-tn.mygovonline.com`, searched by owner name. It returns the parcel address and unpaid tax years.
- A release recorded at the Register of Deeds clears that instrument. The amount on the DataSift record has to be rewritten. A record whose liens are all released comes off the Liens list.
- The running set (`lien_releases.json`, `lien_amounts.json`, `lien_records.json`) lives in the scratch folder. A cleanup of downloads must not delete that set.

## Evictions

- One PDF per court date: `https://www.knoxcounty.org/civil/pdfs/civil_dockets/DailyDkt` plus the date. The county keeps an irregular window. A date that 404s is gone. There is no back archive.
- Detainer cases are not labelled on that PDF. The county says they are heard Tuesdays in Fifth Sessions Court, and the detainer docket itself is only posted on paper at the clerk's office.
- Classify by the plaintiff. A debt buyer (Midland Credit and the same kind of collector) is not a landlord. Match landlord words on word boundaries. A surname that contains "court" is not a landlord.

## Condemnations

- Better Building Board certifications and Public Officer orders. The city overwrites the agenda each cycle. A cycle that is not saved while it is up is gone.
- The old civiclive CDN still returns HTTP 200 for `agenda_bbb.pdf` and `agenda_poh.pdf`, and the Last-Modified header still changes, but the file has been the June 2026 agendas since then. Do not treat that URL as the current agenda.

## Notices that are not a new list

- tnpublicnotice "Public sales" and "Orders" are read by the upload join. A notice that says trustee or foreclosure is already on the foreclosure feed. Pulling it again duplicates the row.
- Vehicle auctions, storage, impound, marina, and boat sales are not houses.
- A bid advertisement or a public meeting is not a seller.
