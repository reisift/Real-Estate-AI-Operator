---
type: feature
see_when:
  - siftline
  - board
  - boards
  - kanban
  - pipeline
  - card
---
# SiftLine boards

Map: [[datasift/features/index]]

SiftLine is a board with a card for each lead or deal. Drag a card to the next phase and the automation changes the status and makes the task.

| Board | Covers |
|---|---|
| Lead Management | New lead to qualified |
| Acquisitions | Offer to signed contract |
| Transactions | Contract to closing |
| Wholesale, Flips, Rentals | What you do with the house |

## Good to know
- Boards are for **leads**, not for cold calling thousands of people. Use filters for that.
- Finish the task, then move the card.
- Moving a card to Dead, Lost, Ghosting or Not Interested takes it **off the board** and clears its tasks. The record stays in your account.
- A new teammate can't see a board until you add them in Edit Board.
- Professional can have 8 boards. Business and up can have as many as they want.

The daily check is **STAB'M**: Status, Task, Assignee, Board, Messages. If they don't agree, fix that first. See [[datasift/lead-management]].

## For the AI team
- **Which boards exist?** `siftline` lists boards and their phases. It doesn't return the leads.
- **One named phase?** Go straight to `column-cards` with its title. Use `read_dataset` source `column-cards` for all its pages. Ask which title if more than one matches. `card-history` is the timeline.
- **All leads or addresses on a board?** Use `read_dataset` source `board` with the board title. It discovers the phases, checks every page including empty phases, and keeps one row per property with all its phase names. A card count and a unique-property count can differ. Verify `phases_checked`, page coverage and missing location fields before using the result.
- **Comparing those leads?** Use `analyze_data` on the dataset, not its preview. Filter by the property's own county and state. Neither its ZIP, the owner's mailing address nor a city name proves the county. See [[datasift/features/market-research/index]] for ZIP ranks.

`add-card`, `move-card` and `remove-card` are previews only in shared access. Never move a card as a side effect of a read.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/siftline/adding-and-removing-properties-from-a-board|Adding and Removing Properties from a Board]]
- [[datasift/features/siftline/creating-siftline-boards|Creating SiftLine Boards]]
- [[datasift/features/siftline/editing-and-deleting-siftline-boards|Editing and Deleting SiftLine Boards]]
- [[datasift/features/siftline/siftline-overview|SiftLine Overview]]
- [[datasift/features/siftline/filtering-within-your-siftline-boards|Filtering Within Your SiftLine Boards]]
<!-- end help articles -->
