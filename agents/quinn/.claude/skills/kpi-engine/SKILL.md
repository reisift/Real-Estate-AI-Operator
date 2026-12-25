---
name: kpi-engine
description: "Quinn's business brief. Read-only pass over DataSift: records uploaded, texts, dials and conversations, correct numbers, first-time vs follow-up dials by phone status, contact rate, the sales funnel (new, unqualified, qualified cold/warm/hot, not interested, ghosting, dead, lost), offers, contracts, closings, tasks, one line per teammate with their account role, and the live pipeline on every board, each compared with the same days a week earlier. Yesterday every morning; all of last week (Mon to Sun) on Mondays; any period up to 31 days on request."
# Model for the reply after this skill runs. Set by scripts/ab_test_skill.py --apply;
# A/B result 2026-12-24: 86.9% skill-step savings vs anthropic:claude-sonnet-5-5 ($0.00441368 → $0.000576235).
# Savings: reference/cost-savings.md. Log: reference/models.md.
model:
  primary: openrouter:meta/muse-ember-1.1
  fallback: anthropic:claude-sonnet-5-5
---

# KPI Engine (business brief)

**Owner:** Quinn
**Mode:** read-only. Nothing in the account changes. Free reads only; no property usage is spent.
**Delivers:** Quinn's summary, with the brief posted verbatim under it.
**Not this skill:** Roma's `lead-management-kpi-qa` audits the Lead Management board (STAB'M, missing tasks). This skill is the whole company's scoreboard.

## How the job is split

| Piece | Does |
|---|---|
| `scripts/kpi_engine.py` | Pulls DataSift, counts every KPI, renders the brief. Same data, same brief. |
| Tool `kpi_engine` (`app/skills.py`) | Runs the script and hands Quinn the totals. Keeps no state: the comparison is read from the log each run. |
| Quinn | Writes 2 to 4 sentences on top. The brief posts under her; no number is retyped by a model. |
| `config.json` | Timezone, weekly day, the dial floor, people to leave out, extra lead statuses, renamed phases. No ids, no team list. |

Run it by hand: `python Skills/operations/kpi-engine/scripts/kpi_engine.py [--period last_7_days] [--from YYYY-MM-DD --to YYYY-MM-DD] [--weekly] [--json]`. Check the counting rules with no network: `--selftest`.

## Read from the account, not configured

Everything that differs between accounts is read live, so the skill needs no edits when the team or the boards change:

- **Team:** `account/user/` gives each person's name, role and whether they are active. The role shown next to a name is the role the account gave them.
- **Lead statuses:** `status/`, any status with "lead" in it except dead, ghosting, lost and not interested.
- **Boards and phases:** `siftline/board/`, every board in the account's own order. Phases are matched by what their name means (offer, contract, appointment, lost), so renamed or added boards still count.

`config.json` only covers what the API can't know: `excluded_users` (for example a VA who logs in as admin), `lead_statuses` for a status whose name doesn't say lead, `funnel_statuses` for a status whose name doesn't say its funnel stage, `max_phone_lookups` (owner reads to sort dials, default 400), and `phase_roles` for a phase whose name doesn't say what it is (`{"Offer Sent": "offer_made"}`). Roles: `to_acquisitions`, `appointment`, `offer_made`, `offer_accepted`, `offer_rejected`, `contract`, `closed`, `fell_through`, `terminal`.

## Periods

- **No arguments (the schedule):** yesterday, local time. On `weekly_day` (Monday) it is all of last week, Monday to Sunday, with a day-by-day table, so the Monday post covers Saturday and Sunday too.
- **On request:** `period` = `yesterday`, `today` (so far), `last_7_days`, `last_week` (Mon to Sun), `month_to_date`; `weekly: true`; or `from` / `to` dates, 31 days at most. Periods over 10 days show week-by-week rows.
- **+/- numbers:** a day compares with the same weekday last week, and a week with the week before. A period over 7 days compares with the same number of days just before it. Today so far has none. Both periods are read fresh from the log every run.

## Where every number comes from

| KPI | Source and rule |
|---|---|
| Records uploaded | Activity log of type `upload` created in the period: `new`, `updated`, duplicates and skips; SiftMap adds vs file uploads; the lists they went into. Still-processing uploads are called out. |
| Texts out / in | `owner.sms.sent` / `owner.sms.received` |
| Dials | Outbound calls, one per call however many rows describe it (dial, then answer or no answer). |
| Answered, convos 60s+, 2 min+ | The call's answered duration. Three separate numbers, never one "connect rate". |
| Correct, wrong, dead, DNC | Latest phone status per number in the period, credited to the person who set it, else the caller who dialed that number last that day. Uploads and bulk edits are left out. |
| First-time vs follow-up dials | DataSift keeps no dial count per phone, so a dial is sorted by the number's status at the moment it was dialed: blank or UNKNOWN = first-time, anything else (no answer, correct, wrong...) = follow-up. That status comes from the phone status changes around the dial (`[old, new]` on each event); a dialed number with no change in the period is read off its owner record (`owner/{uuid}/`, one paced read per owner, at most `max_phone_lookups`, default 400). Each dial's outcome is where the number's status ended before its next dial. Dials past the cap show as "Not sorted". |
| Marked without a dial | Numbers whose status changed in the period with no dial to them (texts, manual edits). |
| Talk time, inbound | Answered seconds; inbound answered / missed. |
| Records contacted | One per owner: a phone marked correct, or a person (not a sequence, not a bulk edit) moved one of the owner's records to a sales status (any status except ghosting or no contact). A long call on its own is not a contact. Status changes are read with `include_property`, which carries the record's owner, so a correct number and a status change on the same owner count once. |
| Contact rate | Of the records dialed, the share that were contacted. |
| Moved to a sales status | Records a person moved to a sales status (the second half of the contact rule, shown on its own). |
| New leads | A record **entering** a lead status from outside one, once per record. New Lead then Hot Lead is one lead. |
| Sales funnel | Property status changes (bulk edits left out), once per record per step. Stages follow the DataSift global statuses: **unqualified** = No Contact New Lead, Nurture New Lead; **qualified** = Cold, Warm, Hot Lead, entered from outside those three, split by the temperature it entered at; **warmed up / cooled down** = moves between cold, warm and hot; **not interested** = entered Not Interested; **lead to ghosting / lead to dead** = from new, unqualified or qualified into Ghosting Lead / Dead Lead; **lost deal** = entered Lost Deal. A status whose name doesn't say its stage goes in `config.json` `funnel_statuses` (`{"Nurture": "unqualified"}`). |
| Sent to acquisitions | Card moved into Send to Acquisitions or Appointment / Make Offer. |
| Appointments | A phase named pending in person or appointment, or a completed task whose type is appointment (or titled appointment, walkthrough, meeting). |
| Offers made | Card **entering** an offer phase (offer sent or follow-up, accepted, rejected) or under contract from a phase before them, once per record. |
| Accepted / rejected / under contract / closed / fell through | Card entering that phase, once per record per milestone. |
| Deals logged | Deals created in the period, by deal type. |
| Tasks | `task.completed` and `task.overdue` events. |
| Team | Every count above credited to the person who did it. A dial with no name goes to the one caller on that line that day, else the one caller that day, else Unattributed. Rows written by a sequence are "Automations" even though DataSift stamps them with the sequence builder's name. Bulk edits (`source` bulk, upload, import) never count as leads, offers or records worked. |
| Dial floor | `benchmarks.dials_floor_per_caller` (150) per workday, for everyone who dialed. A week is 5 workdays (750); a Saturday or Sunday has no floor. |
| Records moved (per person) | Records that person moved to a sales status, so someone who only works statuses still shows up. |
| Nothing logged | Active users on the account with no dials, texts, tasks, records moved, leads or offers in the period. Workday periods only. |
| Pipeline right now | Live card count in every open phase of every board with open cards (lost, dead, closed, rejected and fell-through phases left out). |
| Property usage left | The monthly allowance balance. |

## The brief

```
Business Brief | {account} | {date}            (Mondays: Weekly Brief | {Mon} to {Sun})
> {callout, only when something crossed a line}

YESTERDAY ({date}) · vs {same weekday last week}
{dials} (+/-) · {convos} · {correct #s} · {new leads} · {offers} · {contracts} · {records uploaded}, each with +/-

MARKETING IN      uploads (new · updated · skipped, by source, into which lists), texts
PHONES            dials, answered %, convos, 2 min+, correct % of dials, wrong/dead/DNC, talk time, inbound,
                  first-time and follow-up dials with the statuses they landed on, marked without a dial
SALES FUNNEL      new leads, unqualified, qualified (cold · warm · hot), warmed up / cooled down,
                  not interested, lead to ghosting, lead to dead, lost deal, to acquisitions, appointments,
                  offers, accepted, rejected, under contract, closed, fell through, deals logged, tasks
TEAM              one line per person (top 8) with their account role; dials under the floor flagged;
                  Automations; active users with nothing logged
PACE              contact rate, records contacted and moved to a sales status, dials per correct number, dials per new lead
DAY BY DAY        weekly brief and any multi-day period
PIPELINE RIGHT NOW   open cards per board and phase, property usage left
```

Callouts (top of the brief, only when true): no calls logged, a full day of dials with no new leads, tasks went overdue, uploads still processing, the activity log too long to read in full.

## Quinn's summary

- **At most 4 sentences, under 700 characters.** One short paragraph, no headers or bullets.
- Lead with what moved the business (leads, offers, contracts) against last week, then the one thing to fix first (a callout, a person below the floor, someone with nothing logged, a stuck phase).
- Numbers exactly as they appear in the tool result (`compare` holds last week's). **No percentages, sums or differences of your own.** No record ids, no phone numbers.
- No calls logged: say it once. Do not say the team made zero calls; say DataSift has no call log for the period.
- Failed run: one sentence that it didn't run and why. The failure message posts below.

## Guardrails

- Read-only: no status, task, card, tag, list or note changes. No texts.
- Never invent a number. A pull that failed is listed at the bottom of the brief as missing, never reported as zero.
- A period longer than 31 days is refused; ask for a shorter range.
