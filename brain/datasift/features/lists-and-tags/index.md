---
type: feature
see_when:
  - system list
  - system lists
  - custom list
  - custom lists
  - list stacking
  - add a list
  - tags
  - phone tag
  - phone tags
---
# Lists and tags

Map: [[datasift/features/index]]

**Lists** say what a property is or where it came from: Tax Delinquent, Probate, a county list. **Tags** are your own labels for what you did with it.

## Two kinds of list
- **System lists** are kept by DataSift. They are added when a property qualifies and, with Auto Update on, removed when it stops. You can't edit them.
- **Custom lists** are yours. They stay until you change them.

All plans get the basic system lists, such as high equity, absentee and foreclosure. Expert, AI and SiftMap Pro get the rest.

A property on several lists is **stacked**. More than one reason to sell usually makes it worth calling first.

## Good to know
- Make a custom list for data DataSift doesn't have, such as a county file. Don't rebuild one that's already a system list.
- Use a tag to start an automation. You can't add records to a sequence in bulk, but you can tag them in bulk.
- Phone tags say who a number belongs to (wife, son, relative). Phone **statuses** say what happened when you called it.
- List, tag and status aren't the same thing. The status is where the lead is right now, and there's only one.

## For the AI team
`system-lists` is DataSift's built-in lists and already has the count (`GET /api/internal/system-list/`). `lists` and `tags` are the ones the account made (`/list/`, `/tag/`). Account absentee is `{"any_system_lists": ["Absentee Owners"]}` on `record-count`. That is not SiftMap `absentee: true`. `phone-tags` is `/api/internal/phone/tag/`.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/lists-and-tags/lists-custom-system-generated-lists|Lists: Custom & System Generated Lists]]
- [[datasift/features/lists-and-tags/adding-and-removing-lists|Adding and Removing Lists]]
- [[datasift/features/lists-and-tags/adding-and-removing-tags|Adding and Removing Tags]]
- [[datasift/features/lists-and-tags/deleting-a-list-from-datasift|Deleting a List from DataSift]]
- [[datasift/features/lists-and-tags/list-folders|List Folders]]
- [[datasift/features/lists-and-tags/lists-page-and-properly-managing-lists|Lists Page and Properly Managing Lists]]
- [[datasift/features/lists-and-tags/deleting-tags-from-datasift|Deleting Tags from DataSift]]
- [[datasift/features/lists-and-tags/property-tag-folders|Property Tag Folders]]
- [[datasift/features/lists-and-tags/tags-overview|Tags Overview]]
- [[datasift/features/lists-and-tags/how-to-switch-from-using-phone-tags-to-phone-statuses|How to Switch from using Phone Tags to Phone Statuses]]
- [[datasift/features/lists-and-tags/understanding-phone-tags|Understanding Phone Tags]]
<!-- end help articles -->
