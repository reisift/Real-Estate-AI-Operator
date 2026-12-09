# How to schedule a skill

Make an employee run one of their skills on their own at a set time, like Roma's Lead Management report every morning. The skill has to be on that employee first ([`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md)). Building the skill is [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md).

---

## 1. Add the schedule

In `agents/<employee>/agent.yaml`, add (or edit) `schedules:`:

```yaml
schedules:
  - skill: lead-management-kpi-qa    # folder name under agents/<employee>/.claude/skills/
    at: "08:54"                      # 24-hour clock: "07:30", "16:00"
    timezone: America/New_York       # yours: America/Chicago, America/Denver, America/Los_Angeles, ...
    days: [mon, tue, wed, thu, fri]  # leave out for every day
    channel: roma                    # channel to post in (name without #, or the channel id), Discord or Slack
```

One employee can have several schedules: add another `- skill:` block. Time zone names: [the full list](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones).

Changing an existing time (for example Roma's) works the same way: edit `at:` and `timezone:`.

## 2. Check it's picked up

```text
python scripts/run_schedule_now.py --list
```

This lists every schedule with its time, time zone and channel, and marks it **active** or **NOT ACTIVE**. Not active means the skill isn't installed or routed yet.

## 3. Test it now instead of waiting

```text
python scripts/run_schedule_now.py <employee> <skill>
```

This posts in the schedule's channel exactly as the real run would, and doesn't use up today's scheduled run. Big reports can take a few minutes.

## 4. Make it live

- **On your computer:** it fires while `python -m app.gateway` is running. If your computer is asleep at that time, it doesn't run.
- **In the cloud:** `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)), or `fly deploy --ha=false -a <your-app>`. Then `https://<your-app>.fly.dev/health` lists the schedule under `schedules`. To force a cloud run:
  `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py <employee> <skill>"`

---

## How it behaves

- It checks every 20 seconds and posts **once per day** per schedule. In the cloud, the day's run is recorded in Supabase's `kv_state` table, so it never double-posts, even after a restart.
- If the machine was down at the scheduled time, it still runs if it comes back within 2 hours. Later than that, it skips to tomorrow.
- Only installed skills that have been routed to a model fire. Others are skipped with a warning in the logs.
- Long reports run in the background, so the employee can still chat while it works.
- Tell people about it: update the employee's `introduction` in `agent.yaml` and the **Scheduled** column in `TEAM.md`.
