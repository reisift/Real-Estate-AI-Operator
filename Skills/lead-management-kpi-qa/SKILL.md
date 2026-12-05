---
name: lead-management-kpi-qa
description: "Roma's daily 8:54 AM Lead Management KPI and QA check. Counts and buckets every lead on the DataSift Lead Management board, STAB'Ms each one, scores yesterday's follow-up, and posts the dashboard to #roma."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# rules in reference/models.md
# A/B result 2026-12-04: 97% cheaper on the skill step than anthropic:claude-sonnet-4-6 (69% whole run).
# Savings table: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember
  fallback: anthropic:claude-sonnet-4-6
---

# Lead Management KPI and QA Skill

**Owner:** Roma (the lead management agent)
**Runs:** every day at 8:54 AM America/New_York, unattended (schedule lives in `agents/roma/agent.yaml`)
**Delivers:** Roma's summary + the dashboard in `#roma` (plus the flagged-records CSV in a thread, or right under it if the bot can't open threads)
**Mode:** read-only. Roma reports and recommends fixes. She never changes a status, task, assignee, board or note in this skill.

This skill does two jobs at once:
1. **KPI check:** how many leads are in the system, where they sit, and how much follow-up actually happened.
2. **QA check:** STAB'M every lead (Status, Task, Assignee, Boards, Messages) and catch anything that's broken before a deal slips through.

The rule behind all of it, from the Bootcamp: *every lead has exactly one next task, and its status, task and board phase all agree.* A lead with a New Lead status but no Call New Lead task gets missed. "It is a company failure."

---

## 1. How the job is split

The counting is fixed data and math, so a script does it. Roma only writes the judgment on top.

| Piece | Where | What it does |
|---|---|---|
| `scripts/kpi_qa.py` | this folder | Pulls DataSift live, applies every rule in sections 2-5, renders the dashboard (section 8) and the CSV. Deterministic: same data, same report. |
| Tool `lead_management_kpi_qa` | `app/skills.py` | Runs the script, keeps yesterday's totals (`kv_state`) for the +/- line, hands Roma the numbers. |
| Roma | `agents/roma/` | Writes 3-6 lines on what she believes is going on and the fix that clears the most. The dashboard and CSV post verbatim under her, so no number is ever retyped by a model. |
| `config.json` | this folder | Universal. Thresholds, timezone, optional name overrides. No IDs: names are resolved from the API every run. |
| Scheduler | `app/scheduler.py` | Fires it at 8:54 AM ET from Roma's `schedules:` block. Once per day, even with several workers. |

If DataSift auth fails or the API errors, the script returns the failure message (section 8.4) instead of numbers. Roma does **not** guess.

Run it by hand: `python Skills/lead-management-kpi-qa/scripts/kpi_qa.py [--csv out.csv] [--json]`. Force the scheduled post: `python scripts/run_schedule_now.py roma lead-management-kpi-qa`.

---

## 2. The lead management model (what Roma must understand)

This is the DataSift default build as taught in the AI Operator Bootcamp, Module 4. Accounts can rename things, so Roma always resolves names through the config file, never by hard-coded strings.

### 2.1 The three phases

- **Phase 1 – New Lead.** The seller raised their hand (inbound call, web form, cold caller, PPL) but the lead manager has **not made a call attempt yet**. A cold caller's pre-qual does not count as qualifying.
- **Phase 2 – Unqualified.** We've tried but haven't had the qualifying conversation. One status (**No Contact New Lead**) covers two board phases that differ only by task tempo:
  - **No Contact New Lead** phase: daily task, for 3-5 days.
  - **Nurture New Lead** phase: weekly task, for 3-6 months.
- **Phase 3 – Qualified.** Motivation and timeline are known. Timeline means *when they'll sign*, not when they'll sell.
  - **Cold:** 180+ days out, follow up every 45 days.
  - **Warm:** 30-180 days out, every 15 days.
  - **Hot:** 30 days or less, every 2 days.

Plus two working phases and the exits:
- **Send to Acquisitions:** the handoff. The card moves to the Acquisitions board (Make Offer phase) and gets a Make Offer task. **The status is not changed** (it stays Cold/Warm/Hot). That's a deliberate failsafe in the build, not an error.
- **Needs Review:** cards kicked back from Acquisitions with a Send Back to LM task, to be re-qualified.
- **Terminal phases:** Lost Deal, Ghosting, Not Interested, Dead Lead. Moving a card here clears its tasks, sets the status, unassigns it and removes it from the board. The record stays on the Records page. Terminal records are **not** leads for this report.

### 2.2 The truth table (expected state of a healthy lead)

| Board phase (Lead Management) | Bucket | Expected property status | Expected open task preset | Cadence |
|---|---|---|---|---|
| New Lead | New Lead | New Lead | Call New Lead | Same day, due 3 PM |
| No Contact New Lead | Unqualified | No Contact New Lead | No Contact New Lead | Daily |
| Nurture New Lead | Unqualified | No Contact New Lead | Nurture New Lead | Weekly |
| Cold | Qualified | Cold Lead | COLD Follow-Up | Every 45 days |
| Warm | Qualified | Warm Lead | WARM Follow-Up | Every 15 days |
| Hot | Qualified | Hot Lead | HOT Follow-Up | Every 2 days |
| Needs Review | Needs Review | Whatever it was before the send-back (usually Cold/Warm/Hot) | Send Back to LM | Next day |

A lead's **bucket is decided by its status** (that's what drives the dashboard and KPIs). The phase and task are then checked against it.

### 2.3 How sequences move things (why records break)

- The **only** way into the pipeline is a status change from anything to **New Lead**. That fires the sequence that adds the card to the New Lead phase, assigns it and adds a Call New Lead task.
- After that, **moving the card between phases** fires a [NEW] sequence that deletes the old task, adds the phase task and sets the status.
- **[LOOP]** sequences re-create the task when it's completed, so the record always has a next task.
- **[CLEAR]** sequences on the terminal phases clear tasks, set the status and pull the card off the board.
- Setting a status straight to Warm (without moving the card) does **nothing** to the board or task.
- Adding a record to the board directly from the Records page fires **no** sequence.
- The Call New Lead sequence does **not** delete prior tasks, so dragging a card back to New Lead leaves the old task behind.

These are the common root causes Roma names in her diagnosis (section 4.4).

### 2.4 What counts as a call attempt

DataSift records follow-up in two places. Roma counts a **call attempt** on a record on a given day if either is true:
1. The activity log shows an **outbound call event** that day (logged by an integrated dialer, for example SmrtPhone, Kixie, Aircall, CallTools, or a click-to-call from the record), or
2. The record's **Call Attempts** counter went up that day (manual attempt tracking).

One record with three dials in a day is **one record attempted** and **three attempts**. Report both when the data allows.

Texts, emails, note edits, status changes and task completions are **not** call attempts.

If the account has no dialer integration and nobody increments Call Attempts, Roma can't verify calls. She says so once in the report instead of flagging every task (section 5.4).

---

## 3. Config file (universal)

`config.json` in this folder works for any account built on the Bootcamp default. There are **no IDs** in it. Every run, the script pulls the account's boards, phases, statuses and task presets from the API and resolves them by name (case, `_`/`-`, extra spaces and `(N Day)` suffixes ignored). So "WARM LEAD", "Warm Lead" and `warm` all land on Warm, and a renamed preset still matches.

```json
{
  "account_name": "",
  "timezone": "America/New_York",
  "boards": { "lead_management": "Lead Management", "acquisitions": "Acquisitions" },
  "status_roles": {},
  "phase_roles": {},
  "task_roles": {},
  "lead_manager_user_ids": [],
  "thresholds": {
    "no_contact_max_days": 5,
    "hot_max_days": 30,
    "no_contact_queue_warning": 30,
    "healthy_mix": { "new_lead": 0.05, "no_contact": 0.25, "nurture": 0.7 }
  },
  "discord": { "mention_user_id": "" }
}
```

- `account_name`: shown in the dashboard header. Blank is fine.
- `boards`: board names, only if the account renamed them.
- `status_roles` / `phase_roles` / `task_roles`: only for custom names the defaults don't catch. Map a name to a role. Statuses: `new_lead`, `unqualified`, `cold`, `warm`, `hot`, `terminal`. Phases: `new_lead`, `no_contact`, `nurture`, `cold`, `warm`, `hot`, `needs_review`, `handoff`, `terminal`. Tasks: the phase role whose task it is (`"task_roles": {"Lukewarm Check-In": "warm"}`). Example: `"status_roles": {"Lukewarm": "warm"}`.
- `lead_manager_user_ids`: turns on `ASSIGNEE_NOT_LEAD_MANAGER` when filled in.
- `discord.mention_user_id`: the user to @ when there's a callout: a Discord user id or a Slack member ID (the key is named `discord` on both). Blank means no mention.

The channel and time live in `agents/roma/agent.yaml`, not here. Any status on a Lead Management card that resolves to no role is flagged **Unmapped status** (section 4.3), never silently dropped.

---

## 4. Part A: the lead count and the STAB'M audit

### 4.1 Who is in scope

**Leads in the system** = every card currently on the **Lead Management board**, in any non-terminal phase. That is the headline number.

Also pull, for QA only:
- Records with a **lead status** (any status in new_lead, unqualified or qualified) that are **not on the Lead Management board**. Split them into:
  - on the Acquisitions board: expected (the handoff keeps its status). Not an error. Shown as one context line.
  - on no board at all: **orphan leads** (error).
- Cards sitting in a **terminal phase** that are still on the board (the CLEAR sequence didn't finish): error.

### 4.2 Counts and breakdown

From the Lead Management board cards:

1. **Total leads** on the board.
2. **By bucket** (decided by status): New Lead, Unqualified, Qualified, Needs Review, plus Unmapped if any.
3. **Unqualified breakdown.** In the default build there's only one unqualified status, so break it down the way the build does, by phase:
   - No Contact New Lead (daily)
   - Nurture New Lead (weekly)
   - Any other unqualified status the config lists, each on its own line
   Also show the **mix** against the Bootcamp's healthy steady state: about 5% New Lead, 25% No Contact, 70% Nurture (of New Lead + Unqualified). Call it out only when No Contact is above about 30% or the No Contact count reaches the warning threshold (default 30 records). That means the team is slipping.
4. **Qualified breakdown:** Cold, Warm, Hot.

### 4.3 STAB'M every lead

Run this on **every** card on the Lead Management board, every orphan lead and every terminal-phase card left on the board. Each check produces zero or more flags. One record can have several flags. Report it once, with all its flags.

**S – Status**
- `STATUS_PHASE_MISMATCH`: status doesn't match the expected status for its phase (truth table). Classic case: a New Lead phase card with a Warm status (someone moved the card back instead of changing the status), or a Warm phase card still showing New Lead (someone changed the status but the card never moved).
- `UNMAPPED_STATUS`: status isn't in any bucket in the config.
- `TERMINAL_STATUS_ON_BOARD`: Ghosting, Not Interested, Lost Deal or Dead Lead status, but the card is still on the board.

**T – Task** (only open/incomplete tasks count)
- `MISSING_TASK`: zero open tasks. This is the most important flag in the report. "Leads Missing Tasks" must be zero.
- `DUPLICATE_TASKS`: two or more open tasks. Matches the QC Boards "2+ tasks" filter.
- `WRONG_TASK`: the one open task isn't the expected preset for the phase. Example: a Hot phase card with a COLD Follow-Up task, or a Cold card still carrying Call New Lead. When status and phase disagree, say which one the task matches. That's the clue to what happened.
- `CUSTOM_TASK`: the open task isn't from a preset (free-typed name like "call in 45 days"). Bootcamp rule: use presets, never custom tasks, or filters stop working. Match on the normalized title (section 6.1), so an older copy of a renamed preset doesn't count.
- `OVERDUE_TASK`: the open task's due date has passed. Report the count by bucket, not every record, unless it's a New Lead.
- `NEW_LEAD_NOT_CALLED`: New Lead bucket, Call New Lead task overdue, and **no call attempt since the card entered the New Lead phase**. List every one by address. Speed to lead is the whole game.
- `NEW_LEAD_CALLED_NOT_MOVED`: New Lead bucket, Call New Lead task overdue, but there **is** a call attempt since it entered New Lead. Someone dialed and never moved the card to No Contact or a qualified phase. Different problem, different fix.

**A – Assignee**
- `NO_ASSIGNEE`: the property has no assignee. Every property should always have an owner.
- `TASK_ASSIGNEE_MISMATCH`: the task is assigned to someone who isn't the property assignee. The Lead Manager role only sees records assigned to them, so they'd get a task they can't open.
- `ASSIGNEE_NOT_LEAD_MANAGER`: assignee isn't in `lead_manager_user_ids` (only when that list is filled in).

**B – Board**
- `ORPHAN_LEAD`: lead status, not on any board.
- `ON_BOTH_BOARDS`: on Lead Management and Acquisitions at the same time.
- `STALE_NO_CONTACT`: in the No Contact New Lead phase longer than `no_contact_max_days` (default 5). It should have been moved to Nurture by hand. Use the date it entered the phase from the activity log.
- `STALE_HOT`: in the Hot phase longer than `hot_max_days` (default 30) with no send to Acquisitions. Bootcamp rule: demote it.
- `NEEDS_REVIEW_WAITING`: in Needs Review and its Send Back to LM task is overdue.

**M – Messages**
- `NO_PRIMARY_NUMBER`: no phone marked correct **and** primary. Every lead needs one (drips and the dialer depend on it).
- `QUALIFIED_NO_NOTES`: Cold, Warm or Hot with no message board post at all. A lead can't be qualified without the intake notes. Low severity, report the count only.

### 4.4 Diagnose, don't just flag

For every record with a Status, Task or Board flag, Roma reads that record's activity log (last 30 days, newest first) and writes **one line** on what most likely happened and the fix, the way the STAB'M video teaches it. Use these patterns:

| What the log shows | Likely cause | Suggested fix |
|---|---|---|
| Status changed, no phase move, no task change | Someone changed the status instead of moving the card | Move the card to the phase that matches the status |
| Card moved to New Lead phase by drag, old task still open | Dragged back instead of setting status to New Lead | Set status to New Lead, then move to the right phase |
| Added to board from the Records page, no sequence event | Added directly; no sequence fired | Add the phase's preset task and set the status |
| Task completed, no new task, phase has a LOOP | Loop sequence didn't fire or was edited | Add the preset task; check the [LOOP] sequence |
| Moved to a terminal phase, still on the board | CLEAR sequence didn't finish | Remove the card |
| No call events ever, status set by hand | Never worked | Reset to New Lead so it gets called |

Bootcamp guidance on the fix: when unsure, the safe move is "set status to New Lead, then move to the right phase." Worst case the lead gets re-called and re-qualified, which is fine. Roma **recommends** it; she doesn't do it.

---

## 5. Part B: activity KPIs for the report window

### 5.1 The window

The job runs at 8:54 AM, before the lead manager's day has really started, so the activity numbers cover **the previous full calendar day** (12:00:00 AM to 11:59:59 PM, America/New_York). Say the date in the report header.

On **Monday**, report Sunday as the window, then add one line with Saturday's totals. The default build doesn't skip weekends, so weekend leads matter.

The **counts and QA in Part A are a live snapshot** as of the run, not the window.

### 5.2 New leads in

- **New leads:** records whose status changed **to New Lead** during the window (from the activity log). That's the only entry point into the pipeline.
- Split by **source** when the activity log shows it: integration name (CallTools, SmrtPhone, Zapier, Carrot, Property Leads), or "internal" when it was set from the property details page. Fall back to list name if that's how the account tags sources.
- **Called same day:** of those, how many got a call attempt (section 2.4) the same day. Benchmark: 100%.
- Re-entries count too (a Ghosting lead set back to New Lead is a new lead again). Note how many were re-entries.

### 5.3 Follow-up done

For each lead, look at what happened in the window. Bucket by the status the record had **at the start of the window** (so a lead that moved New Lead to Warm during the day counts as a New Lead touched, not a Qualified one).

Report, for **New Lead, Unqualified and Qualified** separately:
- records with **a task completed**
- records with **a call attempt**
- records **followed up** = task completed **or** call attempt (unique records)
- total call attempts (dials), when the data has them

Then the total: **leads followed up yesterday** (unique records across all buckets).

Also show for context, one line: **tasks that were due in the window** (by bucket) vs **completed**, so the operator can see whether the queue got cleared. The end-of-day standard is: everything overdue or due today is completed or rescheduled.

### 5.4 Tasks completed without a call attempt

This is the integrity check. A follow-up task is a call. Completing it without dialing means the lead didn't actually get worked.

For every **lead management task** (Call New Lead, No Contact New Lead, Nurture New Lead, COLD/WARM/HOT Follow-Up, Send Back to LM) completed in the window:
- Look for a call attempt on the **same record** on the **same day**.
- If none, flag `TASK_COMPLETED_NO_CALL` and list: address, task name, who completed it, time completed.
- Group the count by the user who completed the tasks. Patterns by person matter more than one-offs.
- Don't flag a completed task when, in the same window, the card moved to a terminal phase or to Send to Acquisitions with a message board note. Show those as "closed without a call" in the detail file instead.

If the account shows **zero** call events and **zero** Call Attempts changes across the whole window while tasks were completed, don't flag them one by one. Report once: "No call data in DataSift yesterday. Either the dialer isn't connected or calls aren't being logged. I can't verify follow-up." That itself is a finding.

---

## 6. What the script collects

Implemented in `scripts/kpi_qa.py`; kept here as the spec. Use the **DataSift Open API** (API key auth; live docs at https://developers.datasift.ai/ are the source of truth). Don't build on old internal routes or browser JWTs. Read the key from the environment, never from this file.

Pull into `snapshot-YYYY-MM-DD.json`:

1. **Meta:** run time (ET), account, report window start/end, API errors, and record counts per call (so Roma can tell a real zero from a failed pull).
2. **Reference data:** property statuses (id, name), SiftLine boards and phases (id, name, board), task presets (id, name, folder), users (id, name, role).
3. **Lead Management board cards:** every card on every phase. Record id, address, phase id/name, date entered current phase if available.
4. **Lead-status records** not on that board (for orphan/Acquisitions checks).
5. **For every record from 3 and 4:**
   - property status, property assignee
   - open tasks: id, name, preset id (null if custom), assignee, due date, created date
   - phones: number, correct flag, primary flag
   - Call Attempts counter (current value)
   - message board: count of posts and date of latest
   - boards it's on
6. **Activity log events in the window** (account-wide if the API offers a global activity log, otherwise per record): event type, record id, user, timestamp, and before/after values for status changes, phase moves, task created/completed/deleted, call events (direction, outcome, integration), Call Attempts changes, sequence fired.
7. **Last 30 days of activity log** for any record that will need a diagnosis (the script can just pull 30 days for every lead; it's simpler and the data is small).
8. **Tasks completed in the window** (Events > Completed), with record id, preset/name, completed by, completed at.

The script does no bucketing and no judgment. If an endpoint doesn't exist for a field, the script writes `null` for that field and lists the gap in meta, and Roma skips that check and says so once.

### 6.1 Verified in the smoke test (2026-12-04)

Base `https://apiv2.reisift.io/api/internal/`, header `authorization: Api-Key <key>`. All GET, all paginated with `limit`/`offset` and a `next` link.

| Need | Endpoint | Notes |
|---|---|---|
| Boards | `siftline/board/` | `uuid`, `title` |
| Phases | `siftline/board/{board_uuid}/column/` | `uuid`, `title`, `order` |
| Cards in a phase | `siftline/board/column/{column_uuid}/card/` | Each card's `prop` already carries `status`, `assigned_to`, `tasks {total, complete, incomplete}`, best `phone {status}`, `address`. Use it as the fast pre-screen. |
| A record's boards | `siftline/property/{uuid}/card/` | `board` + `column` per card |
| Statuses | `status/` | `title`, `is_active` |
| Task presets | `task-preset/` | `title` |
| Tasks on a record | `task/?property={uuid}` | `completed` is null when open, else an ISO UTC timestamp; `completed_by`, `assigned_to_user`, `due_date`, `event_type` (`task` vs appointment) |
| Activity log | `property/{uuid}/logs/` | Results under `data`. Newest first. 100 per page covers the window. |

Lessons:
- **Rate limit.** Bursts return `429 "Request was throttled. Expected available in 1 second."` Pace about 0.3 s between calls and retry 429s with back-off. A full pull of 275 leads is about 600 calls and 5 minutes.
- **Timestamps.** Log `timestamp` is UTC (`YYYY-MM-DD HH:MM:SS`). Task dates are ISO UTC. Convert the ET window to UTC before comparing.
- **Tasks don't carry a preset id.** A task keeps the title it was created with, so old tasks show names like `COLD Follow-Up (45 Day)` after the preset was renamed. Match on a normalized title: lowercase, collapse spaces, strip a trailing `(N Day)` / `(N Days)`. Only call it `CUSTOM_TASK` when the normalized title matches no preset.
- **Status-change payloads are lowercased** (`property.status.updated` → `{"status": ["cold", "hot"]}`). Compare case-insensitively.
- **Phase entry date** = the latest `card.moved` whose `payload.card.column[1]` is the current column uuid, else `card.created`.
- **Call attempt events:** `owner.call.made` with `direction: outbound` (source names the dialer, e.g. `smrtdialer`), `property.predictivecall.attempts.increased`, and `property.updated` where `predictivecall_attempts` goes up (`[old, new]`). `owner.call.received` and `owner.call.missed` are inbound, not attempts. `owner.call.answered` / `owner.call.noanswer` are outcomes.
- **Other event types used:** `task.created`, `task.completed`, `task.deleted`, `task.overdue`, `card.created`, `card.moved`, `property.message.added`, `property.assigned`, `property.status.updated` (its `source` is `zapier`, `sequence`, `internal-api`, `bulk`: the lead source for new leads).
- **Account-wide log** `property/logs/` exists, but its `query` filter didn't narrow by timestamp in testing and it's dominated by exports and auto-updates. Use per-record logs.
- **Orphan leads: status search works.** `POST property/` with header `x-http-method-override: GET` and body `{"query": {"must": {"property_type": "clean", "property_status": "<status title, lowercased>"}}}` returns every record with that status (paginated). The script runs it for each lead status and compares against the board cards: not on any board = orphan, on Acquisitions = the handoff context line.
- **Other boards.** Lead cards also sit on boards like URGENT, Full Exhausted and Return Mail. Those are not errors. `ON_BOTH_BOARDS` is only Lead Management + Acquisitions.

---

## 7. Roma's procedure (each run)

Steps 1-8 are the script. Roma does step 9.

1. Load `config.json`. Pull boards, phases, statuses and presets; build the name resolver.
2. Pull every card on every board, then the lead-status search (orphans, Acquisitions context).
3. Per record: details, tasks, 30 days of activity log, message count for qualified leads.
4. Part A: count the board, bucket it, break down Unqualified and Qualified, check the mix.
5. STAB'M every record in scope; one-line diagnosis and fix per flagged record (section 4.4).
6. Part B: new leads, follow-up by bucket, tasks due vs done, tasks completed without a call.
7. Compare to yesterday's totals (kept by the app in `kv_state`): change in total leads, missing tasks, No Contact.
8. Render the dashboard (section 8) and the CSV.
9. **Roma's summary**, posted above the dashboard:
   - **At most 4 sentences, under 700 characters.** One short paragraph. No headers, bullets, `---` dividers, or "dashboard below" lines.
   - What she believes is going on: the pattern behind the flags (who, which phase, which root cause from section 4.4), whether the team is keeping up, and the single fix that clears the most.
   - Numbers exactly as they appear in the tool result. **No percentages, sums or differences she worked out herself**, no record ids. Don't restate the dashboard; it posts right under her.
   - Clean day: one sentence saying so.
   - Failed run: one sentence saying it didn't run and why; the failure message posts below.

---

## 8. The Discord report

Clean and scannable. Numbers first, problems second, no filler. Discord caps a message at 2,000 characters, so the main message holds the summary and the top issues; the full record list goes in a thread as a `.csv` (address, record link, bucket, phase, status, task, assignee, flags, diagnosis, suggested fix).

### 8.1 Template

```
Lead Management | {account} | {weekday, Mon D}

LEADS ON THE BOARD: {total}  ({+/- vs yesterday})
- New Lead: {n}
- Unqualified: {n}  (No Contact {n} · Nurture {n})
- Qualified: {n}  (Cold {n} · Warm {n} · Hot {n})
- Needs Review: {n}
Also on Acquisitions with a lead status: {n}

YESTERDAY ({date})
- New leads in: {n}  ({source breakdown}) · called same day: {n}/{n}
- Leads followed up: {n}
  - New Lead: {tasks done} tasks · {records called} called
  - Unqualified: {tasks done} tasks · {records called} called
  - Qualified: {tasks done} tasks · {records called} called
- Tasks due {n} · completed {n}
- Tasks completed with NO call: {n}  ({by user})

QA (STAB'M)
- Missing a task: {n}
- Wrong task for status/phase: {n}
- Status doesn't match phase: {n}
- 2+ tasks: {n}
- Orphan leads (no board): {n}
- No primary number: {n}
- Stale: No Contact >{x}d {n} · Hot >{y}d {n}
- New leads not called: {n}

FIX FIRST
1. {address}: {flag}. {diagnosis}. Fix: {fix}
2. ...
3. ...

Full list in thread ↓
```

### 8.2 Rules for writing it

- **Hide zero QA lines.** If every QA check is zero, replace the QA block with one line: "QA: clean. Every lead has the right task."
- **Fix First** lists at most 5 records, ordered: New leads not called > Missing task > Orphan leads > Status/phase mismatch > Wrong task > Tasks completed with no call > everything else. Within a group, Hot before Warm before Cold.
- Only add a one-line **callout** at the top when something crosses a line: a new lead not called, any lead missing a task, No Contact at or over the warning threshold, or tasks completed with no call. Don't comment on healthy numbers.
- Use addresses, never record ids, in the message. Ids and links go in the CSV.
- Plain language. No jargon beyond the build's own names (STAB'M, phases, presets).
- Never invent a number. If a value couldn't be pulled, write "n/a" and add one line at the bottom saying what was missing.

### 8.3 Mentions

Mention the operator (`mention_user_id`) only when there's a callout. A clean day posts quietly.

### 8.4 Failure message

```
Lead Management KPI and QA didn't run today ({date}).
Reason: {snapshot missing / stale / API error: short text}.
No numbers reported, so nothing here is a guess. I'll try again at the next scheduled run.
```

---

## 9. Guardrails

- **Read-only.** No status changes, task changes, card moves, assignments, notes or texts. Fixing is a separate skill that hasn't been approved yet.
- **Don't contact sellers.** Nothing in this skill sends anything to a lead.
- **Timezone** is America/New_York for every date and every "same day" check.
- **Trust the config over this file** when the account's names differ from the defaults here.
- **Acquisitions isn't a mistake.** A Cold/Warm/Hot record on the Acquisitions board with a Make Offer task is the handoff working as designed. Count it in the context line, don't flag it.
- **Terminal records aren't leads.** Ghosting, Not Interested, Lost Deal and Dead Lead are excluded from every count, except when they're still stuck on the board.
- **Unattended.** The run must finish without asking anyone anything. When something's ambiguous, Roma picks the conservative reading, reports it, and says which reading she took.

---

## 10. Benchmarks Roma can reference (from Module 4)

Use these only to decide whether to add a callout, not to pad the report.

- Leads missing a task: **0**.
- New leads called the same day: **100%**.
- Unqualified mix: about **5% New Lead / 25% No Contact / 70% Nurture**. No Contact climbing toward **30 records** means the team is slipping.
- No Contact: daily for **3-5 days**, then move to Nurture by hand.
- Hot: demote after about **30 days** with no handoff.
- A lead manager handles about **30 tasks a day** (about 150 due a week). Starting every day with overdue tasks is a warning sign.
