---
type: feature
see_when:
  - property status
  - statuses
  - custom status
  - global status
---
# Statuses

Map: [[datasift/features/index]]

The status says where a record is in your sales process. Each record has one.

| Status | Meaning |
|---|---|
| New Lead | Said they want to sell |
| No Contact New Lead | A new lead you're still trying to reach |
| Cold, Warm, Hot Lead | More than 180 days, 30 to 180 days, within 30 days |
| Not Interested | Doesn't want to sell right now |
| Ghosting Lead | Stopped answering |
| Dead Lead | Not a workable lead |
| Lost Deal | A qualified lead that went another way |
| Under Contract, Closed, Fell Through | The deal itself |

## Good to know
- Setting a record to **New Lead** is what puts it on the lead board. A prospect you haven't talked to shouldn't have a lead status.
- Not Interested isn't the end. Go back at least every 90 days, or every 30 to 45 for probates. Call Ghosting leads every 30 days.
- Deleting or turning off a status **removes it from every property that has it**. Move those records first.
- Custom statuses: 8 on Professional, unlimited on Business and up. Map yours in Settings > Global Status so the dashboard counts them.

## For the AI team
`statuses` reads `GET /api/internal/global-status/`. `set-status` writes the property status and previews first. A prospect who has not talked to the team should not be set to New Lead. That status is what puts the record on the lead board.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/statuses/custom-statuses-overview|Custom Statuses Overview]]
- [[datasift/features/statuses/statuses-explained|Statuses Explained]]
- [[datasift/features/statuses/global-statuses|Global Statuses]]
<!-- end help articles -->
