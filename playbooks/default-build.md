# Default Build (Quinn)

Cross-check the Default Build. **Not an employee.** Quinn runs this playbook. Do not rebuild a piece that is already intact. Extra boards, tasks, sequences, or presets already on the account stay.

New accounts already have this build. On an existing account, report what is there. Names must match exactly. Sequences find boards, phases, and task presets by title.

SiftMap saved filters are a different skill. This playbook does not create other Records folders.

## Order

1. Read live boards and phases with `siftline`. Read task groups and presets with `task_presets`. Read sequence folders and sequences with `sequences`. Read statuses with `account_statuses`. Read custom field groups and fields with `custom_fields`.
2. `records_filter_presets` `plan` each Default Build folder below.
3. If every named piece is already there, say Default Build is intact. Stop.
4. If a piece is missing, show the operator. After they say yes, create only the missing pieces. Preview first. Commit only after the operator says yes.
5. Build in this order when creating: boards and phases, statuses, tags, task presets, sequences, filter folders and presets, custom fields.
6. A rebuilt sequence is saved switched off, so it can't move cards or clear tasks before the boards and presets it names exist. When everything else is in, list the sequences still off and turn them on with `sequences` `turn-on` as one more previewed write, after the operator says yes. A sequence that was already live stays as it is.

## SiftLine boards

| Board | Phases (in order) |
|---|---|
| Lead Management | New Lead (Unqualified) · No Contact New Lead (Unqualified) · Nurture New Lead (Unqualified) · COLD Leads (Qualified) · WARM Leads (Qualified) · HOT Leads (Qualified) · Send to Acquisitions · Needs Review · Lost Deal · Ghosting Lead · Not Interested Anymore · Dead Lead |
| Acquisitions | Appointment / Make Offer · No Contact - Make Offer · Offer Follow-Up · Offer Rejected · Offer Accepted · Under Contract · Referred Lead · Lost Deal · Send Back to Lead Management |
| Transactions | New Contract · Waiting on Title · Title Issues · Clear to Close · Closed · Fell Through |
| Wholesale | New Contract · Pushing VIP Buyers · Pushing All Buyers · Buyer Found · Assigned · Closed · Fell Through |
| Flips | New Flip · Demo · Rehab · Rehab Complete · Listed · Sold |
| Rentals | New Rental · Demo · Rehab · Rehab Complete · Listed Rent · Rented |

Wholesale, Flips, and Rentals have no sequences.

## Property statuses

new_lead · No Contact New Lead · Cold Lead · Warm Lead · Hot Lead · Ghosting Lead · Dead Lead · not_interested · under_contract · closed · lost_deal · Fell Through

## Tags

Property tags: Do Not Market · Return Mail

## Task presets

Every Default Build preset uses `assigned_to_role: sensei`.

| Group | Preset | Due |
|---|---|---|
| Lead Management | Call New Lead | same day, 20:00 |
| Lead Management | No Contact New Lead | 1 day, all day |
| Lead Management | Nurture New Lead | 1 week, all day |
| Lead Management | COLD Follow-Up | 45 day, all day |
| Lead Management | WARM Follow-Up | 15 day, all day |
| Lead Management | HOT Follow-Up | 2 day, all day |
| Acquisitions | Make Offer | same day, 20:00 |
| Acquisitions | No Contact Make Offer | 1 day, all day |
| Acquisitions | Offer Follow-Up | 2 day, all day |
| Acquisitions | Rejected Offer Follow-Up | 30 day, all day |
| Acquisitions | Send Contract | same day, 20:00 |
| Acquisitions | Send Back to LM | 1 day, all day |
| Transactions | Process Contract | 1 day, all day |
| Transactions | Follow-Up with Seller and Title | 1 week, all day |
| Transactions | Close out Deal | same day, 20:00 |
| Transactions | Fell Through Cleanup | same day, 20:00 |

## Sequences

`[NEW]` = card lands in a phase. `[LOOP]` = task completed, create it again. `[MOVE]` = hand off to another board. `[CLEAR]` = exit: clear tasks, set status, usually remove the card. A sequence cannot be triggered by another sequence's action.

### Lead Management

| Sequence | Trigger | Actions (in order) |
|---|---|---|
| Call New Lead | status → new_lead | Assign property to sensei · task Call New Lead · create card Lead Management ▸ New Lead (Unqualified) |
| [NEW] No Contact New Lead | card → Lead Management ▸ No Contact New Lead (Unqualified) | Clear tasks · task No Contact New Lead · status No Contact New Lead |
| [LOOP] No Contact New Lead | task done "No Contact New Lead" | Task No Contact New Lead |
| [NEW] Nurture New Lead | card → Lead Management ▸ Nurture New Lead (Unqualified) | Clear tasks · task Nurture New Lead |
| [LOOP] Nurture New Lead | task done "Nurture New Lead" | Task Nurture New Lead |
| [NEW] Cold Lead | card → Lead Management ▸ COLD Leads (Qualified) | Clear tasks · task COLD Follow-Up · status Cold Lead |
| [LOOP] Cold Lead Follow-Up | task done "COLD Follow-Up" | Task COLD Follow-Up |
| [NEW] Warm Lead | card → Lead Management ▸ WARM Leads (Qualified) | Clear tasks · task WARM Follow-Up · status Warm Lead |
| [LOOP] Warm Lead Follow-Up | task done "WARM Follow-Up" | Task WARM Follow-Up |
| [NEW] Hot Lead | card → Lead Management ▸ HOT Leads (Qualified) | Clear tasks · task HOT Follow-Up · status Hot Lead |
| [LOOP] Hot Lead Follow-Up | task done "HOT Follow-Up" | Task HOT Follow-Up |
| [MOVE] Make Offer | card → Lead Management ▸ Send to Acquisitions | Move card to Acquisitions ▸ Appointment / Make Offer · clear tasks · task Make Offer |
| [CLEAR] Not Interested | card → Lead Management ▸ Not Interested Anymore | Clear tasks · status not_interested · unassign property · remove card |
| [CLEAR] Dead Lead | card → Lead Management ▸ Dead Lead | Clear tasks · status Dead Lead · unassign property · remove card |
| [CLEAR] Ghosting | card → Lead Management ▸ Ghosting Lead | Clear tasks · status Ghosting Lead · unassign property · remove card |
| [CLEAR] Lost Deal | card → Lead Management ▸ Lost Deal | Clear tasks · status lost_deal · remove card |

### Acquisitions

| Sequence | Trigger | Actions (in order) |
|---|---|---|
| [NEW] Make Offer | card → Acquisitions ▸ Appointment / Make Offer | Clear tasks · task Make Offer |
| [NEW] No Contact Make Offer | card → Acquisitions ▸ No Contact - Make Offer | Clear tasks · task No Contact Make Offer |
| [LOOP] No Contact Make Offer | task done "No Contact Make Offer" | Task No Contact Make Offer |
| [NEW] Offer Follow-Up | card → Acquisitions ▸ Offer Follow-Up | Clear tasks · task Offer Follow-Up |
| [LOOP] Offer Follow-Up | task done "Offer Follow-Up" | Task Offer Follow-Up |
| [NEW] Offer Rejected | card → Acquisitions ▸ Offer Rejected | Clear tasks · task Rejected Offer Follow-Up |
| [LOOP] Offer Rejected | task done "Rejected Offer Follow-Up" | Task Rejected Offer Follow-Up |
| [NEW] Offer Accepted | card → Acquisitions ▸ Offer Accepted | Clear tasks · task Send Contract |
| [MOVE] Under Contract | card → Acquisitions ▸ Under Contract | Move card to Transactions ▸ New Contract · clear tasks · task Process Contract · status under_contract |
| [MOVE] Send back to LM | card → Acquisitions ▸ Send Back to Lead Management | Move card to Lead Management ▸ Needs Review · clear tasks · task Send Back to LM |
| [CLEAR] Lost Deal (Acquisitions) | card → Acquisitions ▸ Lost Deal | Clear tasks · status lost_deal · remove card |
| [CLEAR] Referred Lead | card → Acquisitions ▸ Referred Lead | Clear tasks · remove card |

### Transactions

| Sequence | Trigger | Actions (in order) |
|---|---|---|
| [NEW] Follow-Up with Seller and Title | card → Transactions ▸ Waiting on Title | Task Follow-Up with Seller and Title |
| [LOOP] Follow-Up with Seller and Title | task done "Follow-Up with Seller and Title" | Task Follow-Up with Seller and Title |
| [NEW] Close Deal | card → Transactions ▸ Closed | Status closed · clear tasks · task Close out Deal · unassign property · remove card |
| [CLEAR] Fell Through | card → Transactions ▸ Fell Through | Clear tasks · status Fell Through · task Fell Through Cleanup. Card stays until routed. |

Sequence folders: Lead Management · Acquisitions · Transactions. Call New Lead lives in Lead Management.

## Filter presets

Mine = overdue or due task assigned to the logged-in user:

```json
{"label": "task", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}
```

### 0. My Tasks

```json
[
  {"title": "0. Overdue Tasks", "must": {"tasks": [{"label": "task", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "1. Tasks Due Today", "must": {"tasks": [{"label": "task", "status": {"status": "due_today"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "2. Future Tasks", "must": {"tasks": [{"label": "task", "status": {"status": "to_do"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}}
]
```

### 1. Lead Management

```json
[
  {"title": "0. Call New Lead Tasks", "must": {"tasks": [{"label": "task", "title": "Call New Lead", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "1. Unqualified Lead Tasks", "must": {"any_property_status": ["No Contact New Lead"], "tasks": [{"label": "task", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "2. Qualified Lead Tasks", "must": {"any_property_status": ["Cold Lead", "Warm Lead", "Hot Lead"], "tasks": [{"label": "task", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "3. Leads Missing Tasks", "must": {"tasks_incomplete": [0, 0], "any_property_status": ["new_lead", "No Contact New Lead", "Cold Lead", "Warm Lead", "Hot Lead"]}},
  {"title": "4. Send Back to LM Tasks", "must": {"tasks": [{"label": "task", "title": "Send Back to LM", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}}
]
```

### 2. Acquisitions

```json
[
  {"title": "0. Make Offer Tasks", "must": {"tasks": [{"label": "task", "title": "Make Offer", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "1. Offer Follow-Ups", "must": {"tasks": [{"label": "task", "title": "Offer Follow-Up", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "2. Send Contract Tasks", "must": {"tasks": [{"label": "task", "title": "Send Contract", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "3. No Contact Make Offer Tasks", "must": {"tasks": [{"label": "task", "title": "No Contact Make Offer", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "4. Rejected Offer Follow-Ups", "must": {"tasks": [{"label": "task", "title": "Rejected Offer Follow-Up", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}}
]
```

### 3. Transactions

```json
[
  {"title": "0. Process Contract", "must": {"tasks": [{"label": "task", "title": "Process Contract", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}},
  {"title": "1. Title and Seller Follow-Ups", "must": {"tasks": [{"label": "task", "title": "Follow-Up with Seller and Title", "status": {"status": "overdue"}, "is_completed": false, "any_assigned_to_role": ["me"]}]}}
]
```

### 4. QC Boards

```json
[
  {"title": "Board 2+ Tasks Check", "must": {"any_boards": ["Lead Management"], "tasks_incomplete": [2, null]}},
  {"title": "Board No Tasks Check", "must": {"any_boards": ["Lead Management"], "tasks_incomplete": [0, 0]}},
  {"title": "Board Missing Correct #", "must": {"any_boards": ["Lead Management"], "must_not": {"any_phone_status": ["CORRECT"]}}},
  {"title": "Board Statuses Check (New Lead column)", "must": {"any_boards": ["Lead Management"], "any_columns": ["New Lead (Unqualified)"], "must_not": {"any_property_status": ["new_lead"]}}}
]
```

### 5. Rehash

```json
[
  {"title": "Ghosting Rehash", "must": {"any_property_status": ["Ghosting Lead"], "last_updated_date": [{"field": "status", "options": ["48-months", "quarter"]}], "must_not": {"all_tags": ["Do Not Market"]}}},
  {"title": "Not Interested Rehash", "must": {"any_property_status": ["not_interested"], "last_updated_date": [{"field": "status", "options": ["48-months", "quarter"]}], "must_not": {"all_tags": ["Do Not Market"]}}},
  {"title": "Dead Lead Rehash", "must": {"any_property_status": ["Dead Lead"], "last_updated_date": [{"field": "status", "options": ["48-months", "quarter"]}], "must_not": {"all_tags": ["Do Not Market"]}}}
]
```

## Custom fields

All fields: property, not required, active. Positions follow the order below. Types: `select` dropdown · `number` · `text_input` single line · `text` multi-line · `date`. Check groups and fields with `custom_fields`. Names must match exactly. Do not invent a field.

### Qualifying Questions

| Field | Type | Options |
|---|---|---|
| Seller Timeline | `select` | ASAP (0-30 days) · 1-3 months · 3-6 months · 6+ months · Just exploring |
| Reason for Selling | `select` | Financial hardship · Divorce · Inherited · Tired landlord · Job relocation · Downsizing · Estate/probate · Behind on payments · Pre-foreclosure · Other |
| Asking Price | `number` | — |
| Is Price Flexible? | `select` | Yes, very flexible · Somewhat flexible · Firm on price · Unknown |
| Other Offers Received? | `select` | Yes · No · Unknown |
| Other Offer Amount | `number` | — |
| Previously Listed with Agent? | `select` | Yes · No · Currently Listed |
| What Happens After They Sell? | `select` | Moving out of area · Needs to find new home first · Moving into assisted living · Has another property · Tenant property · Nothing holding them back · Unknown |

### Property Condition - General

| Field | Type | Options |
|---|---|---|
| Overall Condition | `select` | Excellent (move-in ready) · Good (minor cosmetics only) · Fair (needs updating) · Poor (significant work needed) · Distressed · Unknown |
| Interior Condition Notes | `text` | — |
| Exterior Condition Notes | `text` | — |
| Vacancy Status | `select` | Owner-occupied · Vacant · Tenant-occupied · Unknown |
| If Tenant - Lease Status | `select` | Month-to-month · Active lease (note end date) · No lease · Unknown · N/A |
| Junk / Debris Present? | `select` | Yes - significant · Yes - minor · No · Unknown |
| Soft Floors / Water Damage? | `select` | Yes - mentioned by seller · Suspected · No · Unknown |
| Prior Flooding or Mold? | `select` | Yes · No · Unknown |
| Year of Last Major Update | `text_input` | — |
| Photos Obtained? | `select` | Yes - uploaded to record · Yes - in text/email · No · Scheduled |

### CapEx Assessment

| Field | Type | Options |
|---|---|---|
| Roof Condition | `select` | Insurable · Needs Replacement · Recently Replaced · Unknown |
| Roof Age (Years) | `number` | — |
| Roof Notes | `text_input` | — |
| HVAC Condition | `select` | Working · Insurable · Needs Replacement · Unknown |
| HVAC Age (Years) | `number` | — |
| HVAC Notes | `text_input` | — |
| Water Heater Condition | `select` | Working · Needs Replacement · Recently Replaced · Unknown |
| Water Heater Age (Years) | `number` | — |
| Water Heater Notes | `text_input` | — |
| Plumbing Condition | `select` | No Known Issues · Known Issues · Needs Full Replacement · Unknown |
| Plumbing Type | `select` | Copper · PVC · Galvanized · Unknown |
| Plumbing Notes | `text_input` | — |
| Electrical Condition | `select` | No Known Issues · Known Issues · Needs Panel Upgrade · Unknown |
| Panel Type | `select` | Breaker panel · Fuse box · Updated recently · Unknown |
| Electrical Notes | `text_input` | — |
| Junk Removal Needed? | `select` | Yes - significant (est. $3,000-$5,000+) · Yes - minor (est. $1,500) · No · Unknown |
| Junk Removal Notes | `text_input` | — |

### Property Debts & Encumbrances

| Field | Type | Options |
|---|---|---|
| Mortgage Balance | `number` | — |
| Mortgage Status | `select` | Current · Behind 1-3 months · Behind 4-6 months · Behind 6+ months · No mortgage · Unknown |
| Back Taxes Owed? | `select` | Yes · No · Unknown |
| Back Taxes Amount | `number` | — |
| HOA? | `select` | Yes · No · Unknown |
| HOA Monthly Amount | `number` | — |
| HOA Arrears? | `select` | Yes · No · Unknown |
| HOA Arrears Amount | `number` | — |
| Code Violations or Liens? | `select` | Yes · No · Unknown |
| Code Violation Notes | `text_input` | — |
| Open or Unpermitted Work? | `select` | Yes · No · Unknown |
| Unpermitted Work Notes | `text_input` | — |
| Probate / Estate Situation? | `select` | Yes - active probate · Yes - estate (no probate filed yet) · No · Unknown |
| Probate Notes | `text_input` | — |
| Foreclosure Filed? | `select` | Yes · No · Unknown |
| Foreclosure Sale Date | `date` | — |
| Encumbrance Notes | `text` | — |

### Title & Ownership

| Field | Type | Options |
|---|---|---|
| Is Seller the Owner of Record? | `select` | Yes · No - acting on behalf of owner · Partial owner · Unknown |
| Other Owners or Heirs? | `select` | Yes · No · Unknown |
| Other Owners / Heirs Names | `text_input` | — |
| All Parties Willing to Sell? | `select` | Yes · No - one party reluctant · Unknown |
| Attorney or Executor Involved? | `select` | Yes - contact info noted · No · Unknown |
| Attorney / Executor Name & Contact | `text_input` | — |
| Property in Trust? | `select` | Yes · No · Unknown |
| Trust Notes | `text_input` | — |

### Deal Intelligence

| Field | Type | Options |
|---|---|---|
| Seller's Price Expectation Source | `select` | Zillow · Redfin · Agent told them · Neighbor sold for · Emotional · Just a number · Unknown |
| Seller Open to Below-Market Offer? | `select` | Yes · Possibly · No · Unknown |
| Best Price Seller Would Accept | `number` | — |
| Preferred Closing Timeline | `select` | 7-14 days · 15-30 days · 30-60 days · Flexible · Needs time to move |
| Cash or Finance Preference? | `select` | Cash only · Open to either · Unknown |
| How Did They Hear About Us? | `select` | Direct mail · Text campaign · Cold call · Google · Referral · Website · Other |
| Deal Intelligence Notes | `text` | — |

### Appointment & Next Steps

| Field | Type | Options |
|---|---|---|
| Photos on File? | `select` | Yes - uploaded to record · Yes - in text/email · No - need to schedule |
| Field Visit Scheduled? | `select` | Yes · No · Not Needed |
| Field Visit Date | `date` | — |
| Who Will Be Present? | `text_input` | — |
| Property Access | `select` | Full access · Exterior only · No access yet · Tenant present |
| Lockbox / Key Available? | `select` | Yes - have code · Yes - key arranged · No · Unknown |
| Lockbox Code | `text_input` | — |
| Field Visit Notes | `text` | — |
