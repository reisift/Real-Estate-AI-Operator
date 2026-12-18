---
type: feature
see_when:
  - task preset
  - task presets
  - tasks
  - appointment
  - appointments
  - google calendar
  - round robin
  - calendar
  - events
---
# Tasks and appointments

Map: [[datasift/features/index]]

Both live under **Events**. A task is something to do. An appointment has a place and an outcome.

- **Presets** are tasks you've saved. The Default Build automations use them.
- **Round robin** shares tasks out evenly. Set it up even with one person, so adding the next one takes a click.
- **Skip weekends** moves a Saturday or Sunday task to Monday.
- **Google Calendar** syncs once you connect it in Integrations.

## Good to know
- Every lead should have one next task. A lead with none is being forgotten.
- Finishing a looping task makes the next one. Deleting it doesn't.
- When you complete an appointment it asks how it went. If you made an offer, log the offer too.
- If someone can't open a record from their task, the record isn't assigned to them.

## For the AI team
`tasks` and `task` read `/api/internal/task/`. `record-tasks` is the tasks on one property. `task-presets` is what the Default Build automations use. `create-task` needs a preset. `create-custom-task` does not. Completing, reopening, and deleting preview first. Google Calendar is a settings screen, not an action.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/tasks-and-appointments/creating-task-groups-and-task-presets|Creating Task Groups and Task Presets]]
- [[datasift/features/tasks-and-appointments/how-to-create-tasks|How to Create Tasks]]
- [[datasift/features/tasks-and-appointments/events-overview|Events Overview]]
- [[datasift/features/tasks-and-appointments/google-calendar-integration|Google Calendar Integration]]
<!-- end help articles -->
