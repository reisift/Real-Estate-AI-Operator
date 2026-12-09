# First to market

New distress, before a nationwide stacked list has it. The strategy is one records-page filter preset. Whatever matches that preset is the work.

Data gets there two ways. Both are parts of this playbook. Neither is the strategy.

## County

Your county's notices: foreclosure, probate, tax, eviction, code, divorce.

| Piece | What it does |
|---|---|
| Skill `first-market-county-data` | Which office and which page |
| App `bots-and-scrapers` | The bot for that page. You build it once. Then it runs |
| `add-one` or `add-bulk` | Puts the file on the records page. Check `in-account` first so an address you already have is not a second record |

## SiftMap

Nationwide, for a feed the county site does not have. Obituaries are the example.

You save a SiftMap filter for that feed and turn auto-add on (`create-map-filter --auto-add`). New matches download into the account on their own. They land in the same records-page preset as the county rows. Auto-add spends property usage. The create is rejected without SiftMap Pro, or when the match count is over the snapshot cap.

Look at the records page before you search SiftMap. A record already in the account is not a new download.

## The preset

One filter preset for the strategy. County uploads and SiftMap auto-add both have to satisfy it, or the record never shows up in the queue.

That is the whole routing. No second list system.

## What you can run on the records in it

These are skills. They are not steps baked into this playbook.

| Ask | Skill |
|---|---|
| Where is the best data to market? | `sift-market-research`. Atlas |
| Skip trace these | DataSift skip trace on the records in the preset |
| Work them as a niche sequence, or a different strategy | Whichever playbook you point at the same records |
