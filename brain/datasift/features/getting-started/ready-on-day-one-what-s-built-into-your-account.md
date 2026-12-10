---
type: help-article
feature: getting-started
updated: 2026-11-27
source: https://intercom.help/reisift/en/articles/18303135-ready-on-day-one-what-s-built-into-your-account
---
# Ready on Day One: What’s Built Into Your Account

DataSift help article, last updated 2026-11-27. [Read it online with pictures](https://intercom.help/reisift/en/articles/18303135-ready-on-day-one-what-s-built-into-your-account). If a screen looks different from a step here, trust the screen.

**What's changed since:** The AI Operator Bootcamp teaches different timing for a few follow-ups, such as rejected offers and ghosting leads. Use [[datasift/lead-management]] and [[datasift/acquisitions]].

[Watch the video](https://www.loom.com/share/33cf592049e14d7e995cf441d11e2894)

**Every new DataSift account comes with a complete lead management system already built.** We shaped it with six- and seven-figure investors, so it works whether you're brand new or moving over from another CRM. Add your records and start working leads on day one. 🥷

**Already have an account and want this setup?** Read this first.

## First Steps

1. **Invite your team** (if you have one) under **Settings** ➔ **User Management**. See [Adding Users to Your Account](https://intercom.help/reisift/en/articles/5992491-adding-users-to-your-reisift-account) for roles and permissions.
2. **Add records** [from SiftMap](https://intercom.help/reisift/en/articles/9519141-getting-started-with-siftmap) or [upload your own lists](https://intercom.help/reisift/en/articles/8891915-uploading-new-records).
3. **Connect your tools.** See [Integrations Overview](https://intercom.help/reisift/en/articles/8127456-integrations-overview) for your dialer, SMS and more.
4. **Set your time zone** under **Settings** ➔ **Profile**. Task due dates and times depend on it.

## How the Lead Flow Works

Every lead is driven by four things working together:

1. **Status**: where the lead is in the sales cycle
2. **Task**: the next action you need to take
3. **Frequency**: how often that task repeats (daily, weekly, etc.)
4. **Phase**: the column the lead's card sits in on a SiftLine board

When you move a card to a new phase, a sequence (automation) updates the status and creates the right task for you.

## The Lifecycle of a Lead

**Lead Management**

1. **New lead comes in** ➔ call right away.
2. **No answer?** ➔ No Contact New Lead (daily follow-up).
3. **Still no answer after 3–5 days?** ➔ Nurture (weekly) or Ghosting.
4. **Answered?** ➔ Qualify their timeline: **Hot** (follow up every 2 days), **Warm** (every 15 days) or **Cold** (every 45 days).
5. **Ready for an offer?** ➔ Send to Acquisitions.

**Acquisitions**

1. **Appointment / Make Offer** ➔ make the offer the same day.
2. **Can't reach the seller?** ➔ No Contact - Make Offer (daily for 3–5 days). If you reach them, move the card back to Make Offer. If you never reach them, send it back to Lead Management.
3. **Offer made** ➔ Offer Follow-Up (every 2 days).
4. **Offer rejected** ➔ check in every 30 days. After about 3 tries (90 days) with no change, send it back to Lead Management.
5. **Offer accepted** ➔ send the contract the same day, then move the card to Under Contract.

**Transactions**

1. **New Contract** ➔ Waiting on Title ➔ Clear to Close ➔ **Closed**. Closing creates a **Close out Deal** task: upload the HUD / settlement statement, record commissions and finish post-closing items.
2. **Fell Through?** ➔ a **Fell Through Cleanup** task is created and the card stays put until you route it:
  - Price or terms issue ➔ re-offer from Acquisitions
  - Seller no longer selling ➔ set status to New Lead (returns to Lead Management)
  - Can't be fixed ➔ Dead Lead

## Best Practice: Follow STABM

- **S**tatus: check the property status.
- **T**ask: complete tasks daily. No lead should be left without a task.
- **A**ssignee: is the lead assigned to the correct person?
- **B**oard: don't move a card until its task and status are up to date.
- **M**essage: review your messages.

## What's Included

- SiftLine Boards
- Sequences (Automations)
- Task Presets
- Filter Presets
- Custom Fields
- Statuses
- Lists & Tags

You can customize everything below. These defaults give you a proven starting point.

## SiftLine Boards

**SiftLine** is where you work records once they become leads. Each board is a stage of your business, and each column (phase) is a step in that stage.

| **Board** | **What it covers** |
|---|---|
| **Lead Management** | New lead ➔ qualified (Cold/Warm/Hot) ➔ sent to Acquisitions, or closed out as Ghosting, Not Interested, Lost Deal or Dead Lead |
| **Acquisitions** | Make Offer ➔ No Contact ➔ Offer Follow-Up ➔ Rejected or Accepted ➔ Under Contract. Leads can also go to Referred Lead or Lost Deal, or back to Lead Management. |
| **Transactions** | New Contract ➔ Waiting on Title ➔ Title Issues ➔ Clear to Close ➔ Closed or Fell Through |
| **Wholesale** | New Contract ➔ pushing to buyers ➔ Assigned ➔ Closed or Fell Through |
| **Flips** | New Flip ➔ Demo ➔ Rehab ➔ Listed ➔ Sold |
| **Rentals** | New Rental ➔ Demo ➔ Rehab ➔ Listed for Rent ➔ Rented |

**Heads up:** when you move a card to a closed-out phase (Not Interested, Dead Lead, Ghosting, Lost Deal or Referred Lead), the card is **removed from the board**. Its tasks are cleared and the record is unassigned. The property record itself stays in your account with its updated status. Use the Rehash Filters (see Filter Presets section here) to find these leads again later.

The account owner (Sensei) gets full access to every board. To add your team, click **Edit Board** and choose each member's permission: **Just Read** (view only), **Read & Write** (view, add and move cards) or **Admin** (everything, plus edit or delete the board).

## Sequences (Automations)

**Sequences** run automatically when you move a card or complete a task. They update the status and create the next task, so you don't have to. The prefix on each sequence name tells you what it does:

| **Prefix** | **What it does** | **Example** |
|---|---|---|
| **[NEW]** | Card moved into a phase ➔ clears old tasks and creates the right one | [NEW] Offer Accepted creates a Send Contract task |
| **[LOOP]** | Task completed ➔ creates the same task again, so follow-up keeps going | [LOOP] Offer Rejected adds another 30-day check-in |
| **[MOVE]** | Hands the card off to another board | [MOVE] Under Contract sends the card to Transactions |
| **[CLEAR]** | Closes the lead out: clears tasks, sets the status and removes the card | [CLEAR] Dead Lead |

Sequences are on the **Sequences** page, grouped into Lead Management, Acquisitions and Transactions folders. To edit one, open the folder ➔ click the sequence ➔ **Make Changes** ➔ **Save Sequence**.

## Task Presets

Sequences create tasks from these presets automatically. To view or edit them, go to **Tasks** ➔ **Configure Presets**.

| **Board** | **Task** | **Repeats / due** |
|---|---|---|
| Lead Management | Call New Lead | Same day |
| Lead Management | No Contact New Lead | Daily |
| Lead Management | Nurture New Lead | Weekly |
| Lead Management | COLD Follow-Up | Every 45 days |
| Lead Management | WARM Follow-Up | Every 15 days |
| Lead Management | HOT Follow-Up | Every 2 days |
| Acquisitions | Make Offer | Same day |
| Acquisitions | No Contact Make Offer | Daily |
| Acquisitions | Offer Follow-Up | Every 2 days |
| Acquisitions | Rejected Offer Follow-Up | Every 30 days |
| Acquisitions | Send Contract | Same day |
| Acquisitions | Send Back to LM | Next day |
| Transactions | Process Contract | Next day |
| Transactions | Follow-Up with Seller and Title | Weekly |
| Transactions | Close out Deal | Same day |
| Transactions | Fell Through Cleanup | Same day |

Several tasks include notes with step-by-step instructions, for example what to do when you can't reach a seller or when a deal falls through.

**Working with a team?** All tasks go to the account owner (Sensei) by default. To change that, click the three dots next to a preset ➔ **Edit** ➔ assign by **User**, by **Role** (assigns everyone with that role) or by **round robin** (spreads tasks evenly across a group).

## Filter Presets

**Filter presets** are saved searches. Go to **Records** ➔ **Filter Records** ➔ **Load Presets**. Task filters show each team member their own tasks.

| **Folder** | **Use it to…** |
|---|---|
| **0. My Tasks** | See your overdue, due-today and future tasks |
| **1. Lead Management** | Work new, unqualified and qualified lead tasks, and find leads missing a task |
| **2. Acquisitions** | Work Make Offer, Offer Follow-Up, Send Contract, No Contact and Rejected Offer tasks |
| **3. Transactions** | Work contract processing and title/seller follow-ups |
| **4. QC Boards** (new) | Keep the Lead Management board clean: cards with 2+ tasks, cards with no task, cards with no correct phone number, and New Lead cards with the wrong status |
| **5. Rehash** (new) | Find Ghosting, Not Interested and Dead leads that haven't changed in a quarter or more (excluding Do Not Market) so you can market to them again |

## Custom Fields

Your account includes **75 property custom fields in 7 groups**. They're the intake questions your Lead Manager uses on every call, so lead details are captured the same way every time. You can view and edit them under **Settings** ➔ **Custom Fields**.

To learn how to use these fields on calls, see [The Lead Manager Playbook: Turning Marketing Dollars Into Closed Deals](https://intercom.help/reisift/en/articles/14646968-how-to-the-lead-manager-playbook-turning-marketing-dollars-into-closed-deals).

| **Group** | **Fields** |
|---|---|
| 1. Qualifying Questions | 8 |
| 2. Property Condition - General | 10 |
| 3. CapEx Assessment | 17 |
| 4. Property Debts & Encumbrances | 17 |
| 5. Title & Ownership | 8 |
| 6. Deal Intelligence | 7 |
| 7. Appointment & Next Steps | 8 |

## Statuses

**Property statuses** show where a record is in the sales cycle. Sequences set most of them for you.

| **Status** | **When it's used** |
|---|---|
| New Lead | Someone says they want to sell |
| No Contact New Lead | A new lead you're still trying to reach and qualify |
| Cold Lead | Wants to sell in more than 180 days |
| Warm Lead | Wants to sell in 30–180 days |
| Hot Lead | Wants to sell in 30 days or less |
| Ghosting Lead | You haven't been able to reach them for a while. Market to them at least quarterly. |
| Not Interested | They say they don't want to sell. Market to them at least quarterly. |
| Dead Lead | Not a workable lead: unrealistic seller or a bad property |
| Lost Deal | A qualified lead that didn't move forward with you |
| Listed | The property is listed on the market |
| Sold | The property sold after you started marketing to it or pulled the data |
| Under Contract | You've put the property under contract |
| Closed | The deal closed and you've been paid |
| Fell Through | The contract fell apart before closing |

Your account also includes default **Contact Statuses** (e.g., Buyer, Contractor, Agent) to organize contacts in the Phonebook.

## Lists & Tags

**Lists** organize your data by source and by pain point (vexation), plus some property types like warehouses. When you upload, choose **Add Data** ➔ **Add to an existing list**, or create a new one.

**Property Tags** add detail to a property. **Do Not Market** and **Returned Mail** are already created. You can add your own from the Tags page, during upload or directly on a record.

**Phone Statuses** mark numbers as correct, wrong, dead, DNC, etc. **Phone Tags** label a number's relationship to the owner (e.g., Husband, Wife, Son, Daughter).

## 💡 What's Next?

👉 See a real campaign in action: **[Building a Marketing Campaign for Off-Market Real Estate in Less Than 30 Minutes](https://intercom.help/reisift/en/articles/10386670-building-a-marketing-campaign-for-off-market-real-estate-in-less-than-30-minutes)**

**Need help?** Search our **[Help Center](https://intercom.help/reisift/en/)** or click **Talk to Us** in your account to reach our Support Ninjas.

## Applying the Default Build to an Existing Account

Already using DataSift and want the same setup new accounts get? Here's how.

1. **Clear out the old versions.** Delete (or rename) your SiftLine boards, sequences, task presets and filter presets related to **Lead Management**, **Acquisitions** and **Transactions**.
2. **Contact us.** Click **Talk to Us** in your account and ask our team to apply the default build.

You'll get everything listed in What's Included above: all six SiftLine boards, sequences, task presets, statuses, filter presets (including QC Boards and Rehash), 75 custom fields, and the **Do Not Market** and **Returned Mail** tags.

## 🧠 FAQ

### Do I need to delete everything?

**No.** Only items related to Lead Management, Acquisitions and Transactions.

Want to keep your old boards while you move cards over? Rename them first (anything other than "Lead Management," "Acquisitions" or "Transactions"). The same goes for sequences. Just know the new sequences only work with the new boards and task presets.

### Will my tags be deleted?

No. Your existing property tags stay. We only add **Do Not Market** and **Returned Mail**.

### Do I need to delete my filter presets?

Only the ones in folders named **My Tasks**, **Lead Management**, **Acquisitions**, **Transactions**, **QC Boards** or **Rehash**. You can also move them into "Default" and delete the empty folders. A preset with the same name as a default one may be overwritten.

### Will tasks already on my records be deleted?

No. Tasks already on records stay. Task **presets** with the same names may be replaced, so delete your Lead Management, Acquisitions and Transactions presets first.

### Will this delete any statuses?

No, but it will **turn off** some existing property statuses. If you have statuses similar to the ones in the status table above, you can tag those records and move them to the new status, then delete the old one.

### Related Trainings:

[Adding Users to Your Account](https://intercom.help/reisift/en/articles/5992491-adding-users-to-your-reisift-account)

[Integrations Overview](https://intercom.help/reisift/en/articles/8127456-integrations-overview)

[Editing and Deleting SiftLine Boards](https://intercom.help/reisift/en/articles/6637055-editing-and-deleting-siftline-boards)

**Article Translations:**

[View in Portuguese here](https://intercom.help/reisift/pt-BR/articles/11049305-desbloqueie-o-poder-da-sua-conta-reisift)

[View in Spanish here](https://intercom.help/reisift/es/articles/11049305-desbloquea-el-poder-de-tu-cuenta-reisift)

[View in Tagalog here](https://intercom.help/reisift/en/articles/11140774-i-unlock-ang-buong-lakas-ng-reisift-account-mo)
