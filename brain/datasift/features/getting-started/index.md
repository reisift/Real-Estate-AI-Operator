---
type: feature
see_when:
  - getting started
  - new account
  - default build
  - ready on day one
  - set up my account
  - first steps
---
# Getting started

Map: [[datasift/features/index]]

Every new DataSift account arrives with a lead management system already built, called the Default Build: boards, statuses, tasks, filters, automations and 75 custom fields. You can change all of it. Most people do better running it as it is for a few weeks first.

## Set up in this order
1. Set your time zone in Settings > Profile. Task due times follow it.
2. Invite your team in Settings > User Management.
3. Turn on Auto Update in Settings > Auto Update. It is off until you do.
4. Connect your phone and Google Calendar in Settings > Integrations.
5. Add records from SiftMap or upload a list.
6. Change the default task presets so they go to the right person. They start out assigned to the account owner.

## How a lead moves
Four things travel together on every lead: the status, the task, how often the task repeats, and the board phase. Move the card and the automation changes the rest.

| Temperature | Wants to sell | Follow up |
|---|---|---|
| Hot | within 30 days | every 2 days |
| Warm | 30 to 180 days | every 15 days |
| Cold | more than 180 days | every 45 days |

The automations are named by what they do. **New** means a card entered a phase. **Loop** means the task comes back when it is finished. **Move** sends the card to another board. **Clear** closes the lead out.

## Practice run
Add five records from SiftMap, tag them, and walk one from New Lead through Cold, Warm and Hot to Dead. Watch the status and task change at each step, then read the activity log. After three to five records it feels automatic.

Already have an account and want this setup? Ask DataSift support, through Talk to Us, to apply the default build. Read [[datasift/features/getting-started/ready-on-day-one-what-s-built-into-your-account|Ready on Day One]] first, because it explains what gets replaced.

## For the AI team
The Default Build is already in the account. Read it instead of describing a generic CRM. `siftline` for the boards, `statuses`, `filter-presets`, `task-presets`, and `custom-fields`. `me` is `GET /api/internal/user/` when they ask whose key this is. Time zone, invites, and Auto Update are settings screens, not actions.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/getting-started/how-to-the-lead-manager-playbook-turning-marketing-dollars-into-closed|How To: The Lead Manager Playbook — Turning Marketing Dollars Into Closed Deals]]
- [[datasift/features/getting-started/ready-on-day-one-what-s-built-into-your-account|Ready on Day One: What’s Built Into Your Account]]
- [[datasift/features/getting-started/datasift-additional-resources-and-training|DataSift Additional Resources and Training]]
- [[datasift/features/getting-started/getting-started-with-datasift-your-first-steps|Getting Started with DataSift: Your First Steps]]
- [[datasift/features/getting-started/real-estate-investment-glossary|Real Estate Investment Glossary]]
- [[datasift/features/getting-started/roadmap-explained|Roadmap Explained]]
- [[datasift/features/getting-started/how-to-use-the-sensitive-info-feature-in-datasift|How to Use the Sensitive Info Feature in DataSift]]
<!-- end help articles -->
