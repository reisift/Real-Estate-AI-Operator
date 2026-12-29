---
type: feature
see_when:
  - filter preset
  - filter presets
  - filter
  - filters
  - quick filter
  - quick filters
  - saved view
  - views
  - columns
  - stacked
---
# Filters, presets and views

Map: [[datasift/features/index]]

Filters answer "who do I work today?" Save one as a **preset** and it's there tomorrow. Star it as a **quick filter** and it becomes a button on the Records page. A **view** chooses which columns you see.

## Common filters
| To find | Use |
|---|---|
| People you haven't called | Call attempts 0, phone numbers yes, no status |
| Numbers you still need | Skip traced no, numbers no |
| Stacked records | List count 2 or more |
| Leads nobody is working | Lead status, task count 0 |
| People you can't reach | All numbers wrong, dead or no answer |

## Good to know
- Presets live in folders, and a folder can be shared with certain people or roles.
- New accounts already have folders for My Tasks, Lead Management, Acquisitions, Transactions, QC Boards and Rehash. Look there before building your own.
- A preset that uses a status keeps the old name if you rename the status. Edit the preset too.
- Exclude Do Not Market and recently sold from every marketing filter.

## For the AI team
A preset is how a company saves "who do I call today." `filter-presets` and `filter-preset` read `/api/internal/filter-preset/`. `preset-count` compiles that filter (`POST .../compile/`) and counts records. `preset-records` lists them. `check-filter` tests a filter before `create-filter-preset` saves it. Pass their title. Records keys are in `reference/records-filters.md`. Do not invent a filter key. SiftMap keys are a different list.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/filters-and-views/filter-records-overview|Filter Records Overview]]
- [[datasift/features/filters-and-views/creating-custom-filter-presets|Creating Custom Filter Presets]]
- [[datasift/features/filters-and-views/how-to-rename-delete-and-move-filter-presets-to-folders|How to Rename, Delete, and Move Filter Presets to Folders]]
- [[datasift/features/filters-and-views/filtering-by-phone-status|Filtering by Phone Status]]
- [[datasift/features/filters-and-views/how-to-filter-by-list|How to Filter by List]]
- [[datasift/features/filters-and-views/how-to-filter-by-tag|How to Filter by Tag]]
- [[datasift/features/filters-and-views/how-to-find-stacked-property-records|How to Find Stacked Property Records]]
- [[datasift/features/filters-and-views/how-to-find-vacant-properties-in-your-datasift-account|How to Find Vacant Properties in your DataSift account]]
- [[datasift/features/filters-and-views/last-updated-field-filter|Last Updated Field Filter]]
- [[datasift/features/filters-and-views/lets-talk-about-those-absentee-properties|Lets Talk about those Absentee Properties!]]
- [[datasift/features/filters-and-views/datasift-base-presets|REISift Base Presets]]
- [[datasift/features/filters-and-views/siftline-filters|SiftLine Filters]]
- [[datasift/features/filters-and-views/task-filters-overview|Task Filters Overview]]
- [[datasift/features/filters-and-views/how-to-customize-and-save-views-on-the-records-page|How to Customize and Save Views on the Records Page]]
- [[datasift/features/filters-and-views/speed-up-your-workflow-with-quick-filters|Speed Up Your Workflow with Quick Filters]]
- [[datasift/features/filters-and-views/setting-up-lead-management-filter-presets|Setting up Lead Management Filter Presets]]
<!-- end help articles -->
