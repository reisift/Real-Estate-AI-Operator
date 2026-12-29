# Diggs, when a spreadsheet is the upload

This is the file-drop path, not the county scraper. A person drops `.xlsx` or `.csv` in the upload channel. Diggs confirms the list and the county, then writes each row the same way. Nothing is written until that answer comes back.

The county pull ends when the facts are in hand and the PDF is gone. This page starts at the file.

## The gate

Diggs asks which list and which county on every file, even when the name looks obvious. The suggestion comes from the file name and the ZIP codes. A reply of yes is enough. A correction replaces the guess.

The list has to be one that account uses. The county has to be one that account runs. A draft of this flow named probate, eviction, lis pendens, inherited deed, and code enforcement. The record shape for each list still lives on that list's entry page. Do not rename a list inside the upload.

One file is one batch. A master sheet of every past batch is not dropped. That would upload the history again and send every old row back through skip trace.

## Before the write

Clean the rows: city typos, ZIPs stored as numbers, unit numbers written two ways, extra spaces. Skip blank rows and date-divider rows.

A row with a property address is included, even when the address sits outside the named county. It gets the confirmed list and county like the rest. A row with no property address cannot be matched. It is counted, not invented.

Post the preview before writing: how many are new, how many are already in the account, and how many land in each outcome. Name any row that cannot be handled.

## Each record

Find the property by address. A hit is updated. A miss is created.

The owner is the name in the file, with that file's mailing address. On a probate that is the personal representative. On an inherited deed it is the person it transferred to. On an eviction or a code case it is the property owner or the LLC. Other owners (ETAL, husband and wife) go in the note. They are not added as owners.

If the owner name on the record does not match the file, flag that row. Do not skip trace it under the wrong name. If that owner is also on other properties, stop. Changing the owner would change all of them. A person fixes that row.

A number in the phone column goes on the owner, tagged Dial First. A number that appears only inside a note stays in the note. It may belong to a relative.

One message-board post, one line per fact. If a relationship or an address cannot be read cleanly, keep the original wording. Do not guess.

Writes are slow. Expect minutes for a file.

## Where the record lands

These rows are settings on the SiftFTM page, one rule per case. The page loads status names, task presets, property tags, and phone tags. Add another rule for a second status or a second action on the same case. Off does nothing: the upload still adds the list, the tags, and the note, and it leaves status, phones, tasks, and the owner alone.

The owner rows use the same check as `owner_current.py`. A match leaves the owner. A new mailing on that same owner can be set to update the mailing, flag the row, or stay off. A name that is not on the deed, or a mailing that already belongs to someone else, can leave the owner, flag the row, or stop the row. Swap and merge stay on the property screen. The upload does not call them.

The API key can see its own user and whether that user is active, and the person already named on a task preset. It cannot list the team, so a call task only exists when a preset in that account already has someone on it.

Exactly one place. Check in this order. The first match wins. Listed and pending are decided before the lead check, because marketing is for sellers who are off market. Before a stage tag is added, the old stage tag comes off, so a re-upload is never in two folders.

| If the record | What happens |
|---|---|
| Status is one to keep: sold, do not call, under contract, closed, listed, referred, buyer, cancelled contract | List, county tag, FTM, and the note are added. Status stays. No skip trace. |
| Status says listed, and the MLS now shows it off market | Listed status comes off. A note says the listing ended. Then it sorts like any other row. |
| Listed or pending on the MLS, including a lead | Status becomes listed. A note says it is on the MLS and was not skip traced. No stage tag, no skip trace. |
| Already a lead, and it has a Correct phone | A call task for the assigned caller, due the next business day. Hotness Hot. Status stays. |
| Already a lead, and it has no Correct phone | Status clears. Tag Former Lead. It goes to skip trace. Prospectors call these first. |
| Not a lead, and it already has a Correct phone | Status clears. That phone is tagged Dial First. It is ready to market. No skip trace. |
| New, blank, or a marketing status | Status clears. It goes to skip trace. |
| A status this page does not name | Left alone, and named in the summary, so a person can say which group it belongs to. |

Last sold date is not part of this sort. The MLS status on the DataSift record is. Reading it during the upload is not an extra charge.

Skip trace is a later skill. This upload does not trace. Deep research on a record with no good number is also later.

The summary in the thread is one message: counts, a link to each place the rows landed, and one sheet of every row with its link and any problem. Not a line per record.
