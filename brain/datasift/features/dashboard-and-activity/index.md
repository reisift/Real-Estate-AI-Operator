---
type: feature
see_when:
  - dashboard
  - kpi
  - activity page
  - notification
  - notifications
  - export file
  - download my file
---
# Dashboard, activity and notifications

Map: [[datasift/features/index]]

The **dashboard** shows your totals, new records by list, the Lead to Deal Funnel, skip trace status, tasks and appointments, and call time for each person. It stays mostly blank until you have records and people working them.

The **Activity page** is where you check on anything that runs in bulk: uploads, downloads, skip traces, mail, and records sent to a dialer. If someone asks whether their upload finished, look here.

The **bell** tells you about tasks, messages, assignments, boards and automations.

## Good to know
- The funnel reads your global statuses. If you made your own statuses, map them in Settings > Global Status or the funnel will miss them.
- Call Duration works with smrtPhone and Kixie.
- "Newly vacant" means a property became vacant in the last 30 days.

## For the AI team
`activity` is this page's bulk jobs: uploads, exports, skip traces (`GET /api/internal/activity/`). The activity log on one property is `record-log`, not `activity`. `calls` counts `owner.call.made` on `/api/internal/property/logs/` for one day. `GET /api/internal/dashboard/` is published and has no action. Do not invent KPI numbers from it. Roma's lead-management check is its own skill.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/dashboard-and-activity/dashboard-overview|Dashboard Overview]]
- [[datasift/features/dashboard-and-activity/notifications|Notifications]]
- [[datasift/features/dashboard-and-activity/activity-page-overview|Activity Page Overview]]
<!-- end help articles -->
