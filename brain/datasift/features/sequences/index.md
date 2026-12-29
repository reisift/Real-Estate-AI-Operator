---
type: feature
see_when:
  - sequence
  - sequences
  - automation
  - automations
  - automate
  - trigger
---
# Sequences

Map: [[datasift/features/index]]

A sequence has a **trigger** (a status changes, a card moves, a tag is added), a **condition** (to which one?), and **actions** (make a task, move the card, change the status, send a text, call a webhook).

New accounts have about 30, in Lead Management, Acquisitions and Transactions folders. Learn those before building your own.

## Good ideas
- **A tag that starts work.** Tag a property "hot focus" and a research task appears.
- **Contract follow-up.** When Send Contract is done, add a Contract Follow Up task that repeats until it's signed.
- **Hand a lead to an AI agent.** New Lead > webhook. See [[datasift/features/open-api/index]].

## Good to know
- Name it "trigger -> result" so you can find it.
- Add a condition. "Any tag added" fires on every tag.
- The activity log shows when one ran.
- If you rename a status, rebuild the sequences that use it.
- Do the job by hand until it's a habit, then automate it.

## For the AI team
There is no sequence action. Do not invent a trigger route. Whether one ran is on `record-log`. The card move and the task it created are `record-cards` and `record-tasks`. A webhook out of a sequence is the Open API page, not a call this client makes.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/sequences/how-to-create-sequences|How to Create Sequences]]
- [[datasift/features/sequences/editing-and-deleting-sequences|Editing and Deleting Sequences]]
- [[datasift/features/sequences/how-to-search-for-sequences|How to Search for Sequences]]
- [[datasift/features/sequences/managing-sold-properties|Managing Sold Properties]]
- [[datasift/features/sequences/organizing-sequences-with-folders|Organizing Sequences with Folders]]
- [[datasift/features/sequences/adding-new-leads-to-a-siftline-board-using-sequences|Adding New Leads to a SiftLine board using Sequences]]
- [[datasift/features/sequences/moving-cards-to-another-siftline-board-using-sequences|Moving Cards to another SiftLine board using Sequences]]
- [[datasift/features/sequences/sending-sms-and-emails-with-sequences|Sending SMS and Emails with Sequences]]
<!-- end help articles -->
