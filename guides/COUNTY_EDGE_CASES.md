# County bot edge cases

Read the section for the list before you build or fix a user's county pull. These are the misses that add the wrong house, skip a real one, or spend a model on a PDF a library can read.

A county that does not show one of these is fine. A bot that assumes the opposite is not. Case-number shapes, button labels, and which row is locked are local. Do not copy one county's screen onto another. Those local facts go in that county's `states/<state>/<county>/<county>_county.md`, and nowhere else. Okaloosa is `okaloosa_county.md`. Knox is `knox_county.md`. The pull deletes downloads. That file stays.

The record itself (owner, message board, tags, custom fields) stays on the entry page for that list. This page is what to look for while the pull is being built. When a new list gets its own traps, add a section. Do not bury them in a county script.

## Probate

Record rules: [`SiftStack/apps/SiftFTM/probate-entry.md`](../SiftStack/apps/SiftFTM/probate-entry.md).

A probate filing means someone died. The first question is whether that person owned real property.

### The case is not the deal

- The house is in the petition's assets. It is not the case header, and it is not the decedent's last address.
- A bank account, a car, or personal property only is not a record.
- A last address the heir already owns, where the decedent was living, is usually not the deal. Note that they were living there.
- A half interest in a named street is the property. Search that address before adding anything else on the petition.
- Land shows up as a parcel, not a house number. Search the parcel on the appraiser. There is no street to type.
- A summary case with a dollar cap can still name a house. The cap is not "no property."
- A civil case from the same year is not probate. The case type decides. Foreclosure and eviction stay on their own lists.

### Which paper to open

- Open the petition for administration, including a petition for summary administration. That paper is the asset list.
- Do not open every row that says petition. Exempt property, discharge, and the other petitions stay closed.
- A petition to determine homestead names the residence. Read it when the administration petition does not state the house. It is not the asset list by itself.
- One docket line can name two papers in the same image. Open that image when one of them is the administration petition.
- A death certificate on the docket is the flag `death certificate filed`. Do not download the certificate.
- A notice of trust often has no street. Search the trust or the last name on the appraiser. Do not invent an address.
- Leave out caveat, curatorship, disposition without administration, trusts, and foreign wills unless the operator asked for that list.

### What the words mean

- The applicant is not the personal representative until letters issue. The owner on the record is the personal representative, or the heir you would call. The deceased is not the owner.
- "Surviving spouse, if any" is boilerplate. "Was not married" is the answer. A wife or husband who is actually named still counts.
- The party label on the header beats a guess from the prose.

### The clerk's screen

- Search the case number as printed. A file number and the court's case number are often different. Do not rewrite one into another county's pattern until a search opens the same estate.
- Keep the number that searches back to the same case. A suffix on the court screen (`:NRE`, `:RES`) is not part of the case number.
- Click the result in the same session. A detail URL built by hand often fails.
- Logged out, case documents do not open. Logged in, a row with a document link opens.
- The lock is the row that cannot be clicked, usually the one whose only control is an email request. A color key, a legend, or a class that also sits on public files is not the lock.
- The results table can draw the same row twice, one locked and one open. Keep the open one.
- A locked administration petition gets one request, then a daily recheck. Do not request the death certificate. Do not submit a pile of requests the operator did not ask for.
- Do not skip a case because it was locked this morning. Search it again when the recheck runs.

### Reading the PDF

- A Python PDF library reads the text layer. That is not a model call and it does not spend AI.
- A scan with no text layer comes back empty. A model is only for that PDF, and only when the operator has set a key for it. Do not send a text-layer petition to a model.
- Keep the facts (who died, spouse or not, the property lines). Do not keep the PDF, the clerk page, the full petition text, or a JSON dump of the case.
- Strip Social Security numbers before anything is stored or shown.

### Before a record is written

- Find the street in the account first. A hit is an update. Do not add a second record for another address that happened to be on the petition.
- If the current owner is a different person and that owner is on other properties, stop. Changing that owner changes every property they are on.
- Abbreviate the street suffix (`RD`, not `Road`), or the address search misses the row. Do not put a junior suffix on the name.
- The parcel id is for the appraiser search. It is not an upload column.
- Property status stays blank. Skip trace happens after the record is in the account. The add itself does not trace, and it does not call a model.

## Foreclosure

Record rules: [`SiftStack/apps/SiftFTM/foreclosure-entry.md`](../SiftStack/apps/SiftFTM/foreclosure-entry.md).

Probate is finished first. These cases take longer, and the address on the docket is often the wrong house.

### Which cases

- Circuit civil, then real property mortgage foreclosure. Homestead foreclosure is the one that carries a value.
- The plaintiff is a mortgage company, a lender, or a bank, against a person. Association versus a person, and a person versus a company, stay out. Negligence and contract indebtedness stay out.
- A probate number and a foreclosure number can share a year. The case type decides which pull owns it.

### Which paper

- The complaint is the document. The lis pendens cover is a few pages and does not have the house or the amount.
- The lender's contact sheet is not used. The original note and the full complaint can run dozens of pages. Read them for the address and the amount due. Do not attach that PDF to the record.
- The line that names the house says the mortgage secures a lien on the following property. Add that house. The defendant's address on the docket is usually that house, and sometimes it is not. A defendant who has moved still has the house in the complaint.
- Unknown tenants are people living there. The United States, a builder, or another company on the case is a defendant to note, not the owner.
- The same PDF rule as probate: a Python library reads a text layer. A model is only for a scan with no text, and only when a key is set.

### Before a record is written

- Search the address. A hit is an update.
- The list is Lis Pendens. The amount saved is the amount due in the complaint, not the original note, and not the whole debt.
- The owner's mailing address stays as the record shows it when the complaint puts them somewhere else. Skip trace finds the current one, after the record is in.
- An older lis pendens on the same property, with a different case number, is context. It does not replace the new case number.
- Open the address in SiftMap before adding it. Leave out a condo, negative equity, new construction, and a builder LLC still on title. If the current owner on SiftMap is a different person from the defendant and the complaint does not say which house, do not add it.

## A spreadsheet is a different job

A file dropped for upload is not this county pull. That path is an employee confirming the list and the county, then writing each row. The parameters are in [`DIGGS_FTM_UPLOAD.md`](DIGGS_FTM_UPLOAD.md). Do not treat that note as one county's scraper.

## The next list

Eviction, code enforcement, and the other lists get a section here when that bot is built. Same shape: which cases, which paper, what the words mean, how the screen lies, how the PDF is read, and what stops a write. The entry page for that list still owns the record.
