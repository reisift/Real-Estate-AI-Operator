# Probate, when a person or a script adds the record

From Tyler's reviews of VA pulls (Citrus and Okaloosa, 2026). The message board is the part that has to be the same every time. The traps to cover while building the pull, for any county, are in [`../../../guides/COUNTY_EDGE_CASES.md`](../../../guides/COUNTY_EDGE_CASES.md).

## The case number

The cell and the custom field `probate case number` get the case number only. A suffix on the court screen (`:NRE`, `:RES`) is not part of it. Paste it as plain text.

Those probate fields sit in one custom-field folder. `death certificate filed` is true when the docket lists a death certificate. The certificate itself is not downloaded. A later check of the same case number is a status pass: search that number, read what is new on the docket, and update the record. The docket pull does not call a model. A model is only for a petition PDF that has no text layer, and only when `ANTHROPIC_API_KEY` is set.

If a search for that case number does not open the record, it was never saved.

## Who owns the record

The owner on the record is the personal representative, or the heir you would call. The deceased person is not the owner.

The deceased name, the relationship, and the PR's mailing address go on the message board. The PR's mailing address is also the owner mailing address. Writing it only in the note is not done.

Check that mailing address in SiftMap when the person can be found there, then save it.

When the owner already on the record is the decedent, and the personal representative is a different person, the screen's action is Swap Owner from that property. That is one case of the check every upload makes: is the owner on file still current, including Owner 2 through Owner 5 on the deed. Before any owner mailing write, look that mailing up. If another owner already has it, the screen opens the swap-or-merge modal instead of saving the update. The check is in [`guides/owner-changes.md`](guides/owner-changes.md). The pull does not run it yet.

Extra phones showing up after a save means that person was already in the account.

## Which filing

On a Florida court search, `CP` is the probate case. Summary administration and formal administration are different filings. Read the difference before treating them as the same list.

The document to open is the petition for administration. A petition to determine homestead is the filing that marks the residence as the homestead. Read it. It names the house.

## When the petition is locked

Logged in, a docket row with a document link opens. Logged out, it does not. `VOR-key` is on the color key and on public files, so that class is not the lock. The lock is a row marked `unclickable` whose only control is the email checkbox. Skip that row. Do not type the email. The pull reads a document that already has a link.

`python states/florida/okaloosa/okaloosa_probates.py --daily` pulls yesterday, then rechecks every case still waiting. A viewable administration petition is read. A locked one gets one request: the checkbox, VOR Submit, the ClerkQuest login email, Submit. The image does not open on the day of the request. The clerk's own FAQ says the file is usually ready within two business days. Do not request the death certificate. A death certificate on the docket is only the flag `death certificate filed`.

Track every one of those: case number, county, waiting on email (yes or no). Once a day, search that case number. When the petition is unlocked, read it. Do not skip the case because it was locked this morning.

The case number on the petition is the one to keep. It does not always copy cleanly off the docket. Search it back to confirm it opens the same case.

## Which address

The decedent's last address is not automatically the property. Read the assets in the petition.

- A bank account split between the heirs, and no real property, is not a record.
- A last address that the heir already owns, where the decedent was living, is usually not the deal. Note it (`Dad was living with his daughter`).
- A half interest in a named street is the property to add. Search that address first.
- Land shows up as a parcel, not a house number. Search the parcel on the county appraiser. Land is added with that parcel. There is no street to type.

Confirm the name on a hard-to-read petition by searching the mailing address on the property appraiser. If the appraiser has the person, use that name. Do not invent a last name when the search can answer it.

An heir who lives out of state, with the house still here, is a priority call.

If it is already in the account, update that record: probate list, case number, message board, owner mailing address. Do not add a second record for a different address that happened to be on the petition.

Two records for the same address get cut to one.

Street suffixes are abbreviated (`RD`, not `Road`), or the address search misses the row. Do not add a junior suffix to the name.

The parcel ID is for the county search. It is not a column that gets mapped onto the upload.

## The message board

One line per fact. Relationship, colon, name. No sentences. Every heir on the petition goes on the board, because each of them can be skip traced.

```text
Deceased: James Dunn
Wife: Paula Dunn (PR)
```

Every person on the petition, with their address, because each of them can be skip traced:

```text
Deceased: Carmelo Louis Burton Perez
Daughter: Name (PR)
1102 Valor Walk, Crestview, FL 32539
Daughter: Carmen Maria
106 Nevand Dr, Crestview, FL 32539
```

Wife, not Spouse, when she is the wife. Son, nephew, and daughter the same way. `(PR)` on the line of the person who is the personal representative. Do not write "possible owner" or a last-four Social Security number.

A caller note is one extra line when the petition shows it, such as the decedent living with the daughter. It is not a paragraph.

## Tags and the list

List: Probate. Tags: `FTM`, and the week of the year it was pulled (`Week 25 2026`). Date pulled is the day the row was taken. Date filed is the day on the petition. Property status stays blank.

Skip trace happens after the record is in the account. The add itself does not trace. The first numbers can come from DataSift skip trace on that record. More numbers, including the other heirs, come after.

## Already called

If the property is already in the account and has call attempts, those attempts go back to zero when it is put on the probate list as a new pull. A record that was already not interested may need a different channel later. That is a separate decision. It is not a reason to skip the update.

## When it is not clear

Case number, the address in the assets, and needs-review. A person looks at it with Tyler. A checkbox on the sheet means the Sift record is finished, not that the row was typed.
