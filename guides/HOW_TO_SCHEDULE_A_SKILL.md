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
    inputs: {}                       # the tool's inputs; every required one must be here
    active: true                     # false keeps it written down but off
```

One employee can have several schedules: add another `- skill:` block. Time zone names: [the full list](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones).

To change an existing time or time zone, use `python scripts/setup_schedules.py`. It lists every employee's schedules and also updates the `timezone` in the skill's `config.json`, then reinstalls and accepts only the assignments that change touched. Steps: [`MAKE_IT_YOURS.md`](MAKE_IT_YOURS.md). A skill you build gets the same treatment when its `config.json` has a `timezone` setting.

**The same skill twice a day.** Each schedule has an identity, and each identity fires once a day. A skill scheduled once is known by its name. Schedule it twice and each run is known by its time (`lead-management-kpi-qa@08:54`, `lead-management-kpi-qa@16:00`), or give each one an `id:` that stays put when you change the time:

```yaml
  - id: lead-report-morning
    skill: lead-management-kpi-qa
    at: "08:54"
  - id: lead-report-afternoon
    skill: lead-management-kpi-qa
    at: "16:00"
```

Changing an `id:`, or the time of a run without one, counts as a new schedule, so it can fire again the same day.

**What a schedule can't do.** It reads and reports. `inputs:` can't hold `commit`, `confirm`, `post`, `post_note`, `commit_note`, `commit_map` or `spend_usage`. A write or a paid pull still needs the operator's yes in chat. This is enforced while it runs, whatever the skill or the employee's settings allow: a scheduled run opens no paid property detail and changes nothing in DataSift. It can only post its report. A skill that needs paid detail says what's missing instead. The schedule only runs while the employee holds the skill: switch it off in `assignments:` (see [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md)) and the schedule stops too. Set `active: false` on it as well, so `check.py` knows you meant it.

## 2. Check it's picked up

```text
python scripts/run_schedule_now.py --list
```

This lists every schedule with its identity, time, time zone and channel, and marks it **active**, **OFF**, **NOT ACTIVE** (the skill isn't installed or routed yet) or **INVALID** with the reason. `python scripts/check.py` fails on the same problems: an unknown time zone, a time that isn't `HH:MM`, an unknown day, an empty channel, a missing required input, an input the tool doesn't take, a write or spend flag, a skill the employee doesn't hold, or two schedules with the same identity.

## 3. Test it now instead of waiting

```text
python scripts/run_schedule_now.py <employee> <skill>
python scripts/run_schedule_now.py <employee> <skill>@16:00     # or the id, when a skill runs twice
```

This posts in the schedule's channel exactly as the real run would, and doesn't use up today's scheduled run. Big reports can take a few minutes.

## 4. Make it live

- **On your computer:** it fires while `python -m app.gateway` is running. After a change, stop it with Ctrl+C and start it again. If your computer is asleep at that time, it doesn't run.
- **In the cloud:** `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)), or `fly deploy --ha=false -a <your-app>`. Then `https://<your-app>.fly.dev/health` lists the schedule under `schedules`. To force a cloud run:
  `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py <employee> <skill>"`

---

## How it behaves

- It checks every 20 seconds and posts **once per day** per schedule identity. In the cloud, the day's run is recorded in Supabase's `kv_state` table, so it never double-posts, even after a restart.
- If the machine was down at the scheduled time, it still runs if it comes back within 2 hours. Later than that, it skips to tomorrow.
- The run is checked against `agent.yaml` again when it starts. If you deleted, paused or changed the schedule while it waited in line, the old one doesn't run. An edited schedule runs once in its new form.
- Only valid schedules of installed, assigned skills that have been routed to a model fire. Others are skipped with a warning in the logs.
- Long reports run in the background, so the employee can still chat while it works.
- Tell people about it: update the employee's `introduction` in `agent.yaml` and the **Scheduled** column in `TEAM.md`.
