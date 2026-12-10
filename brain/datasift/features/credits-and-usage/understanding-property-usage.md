---
type: help-article
feature: credits-and-usage
updated: 2026-11-18
source: https://intercom.help/reisift/en/articles/17603450-understanding-property-usage
---
# Understanding Property Usage

DataSift help article, last updated 2026-11-18. [Read it online with pictures](https://intercom.help/reisift/en/articles/17603450-understanding-property-usage). If a screen looks different from a step here, trust the screen.

🆕 **Monthly Limit is now called Property Usage.** Each account has a free monthly Property Usage limit. Once you reach it, you can keep working by using your account credits.

## What is Property Usage?

Property Usage is one shared monthly allowance. It's used when you:

- Upload **new** addresses that we enrich in your account
- View a property detail page in SiftMap
- Add properties from SiftMap to your account
- Retrieve property data through the DataSift API
- Have automations and AI tools retrieve property data for you

There are no separate upload, SiftMap, or API balances. They all draw from the same Property Usage limit.

## How Property Usage is counted

Property Usage is based on **how much property data you use**, not how many clicks or requests you make. In general, **1 property = 1 use**.

| **What you do** | **Property Usage** |
|---|---|
| Upload 10,000 addresses, of which 8,000 are new to your account | 8,000 |
| Upload a file that only updates properties already in your account | 0 |
| View 50 property detail pages in SiftMap | 50 |
| View a property in SiftMap, then add it to your account | 1 (adding doesn't use another) |
| View a property in SiftMap that you've already added to your account | 0 |
| Add 5,000 properties from SiftMap to your account without viewing them first | 5,000 |
| Retrieve full details for 1,000 properties through the API | 1,000 |
| An automation or AI tool retrieves property details for you | 1 per property |

## Uploads: only new addresses count

When you upload a file, Property Usage applies only to **new addresses that we enrich** in your account. Updating data on properties you already have does not count toward your usage.

If an upload goes past your free limit, **credits are charged for every address in the file at upload**. Once we’ve checked which addresses are already in your account, those are refunded. You’ll see this as **Property usage refund** in your **credit history**.

## Viewed properties in SiftMap

Each time you open a property detail page in SiftMap, it uses **1** of your Property Usage.

- **Adding after viewing is free.** If you add a property to your account after viewing it, adding it doesn't use another.
- **Added properties are never charged again.** Once a property is in your account, you can view it in SiftMap anytime at no charge.
- **Views reset on the 1st of each month.** If you viewed a property but didn't add it, viewing it again in a new month uses 1 again.
- **See what you’ve already viewed.** In SiftMap, go to **More → Already Viewed** and select **Show only viewed records** to see the properties you’ve viewed this month.

## Adding properties from SiftMap

When you add properties from SiftMap, we skip any you’ve already viewed this month or already have in your account. You’re only charged for the rest. The screen shows how many **new properties count toward your usage limit** before you confirm.

Properties you’ve already viewed this month show **Add to account – Free**.

If the new properties go past your free limit:

- **Enough credits, auto-use off:** you’re asked to confirm the charge.
- **Not enough credits:** you’re asked to add credits. You can pick a saved card from the dropdown.
- **Auto-use on:** the credit confirmation is skipped. You’ll still see the **Add properties** screen so you can choose a list and other options.

## What's free

You can explore SiftMap without using Property Usage:

- Navigating the map
- Changing filters
- Viewing total counts and summary results
- Viewing brief previews with limited information

**CRM activity is never charged.** Tasks, notes, tags, sequences, and other CRM activity in your account don't count toward Property Usage.

## Free monthly Property Usage by plan

| **Plan** | **Free monthly Property Usage** |
|---|---|
| Professional | 10,000 |
| Business | 25,000 |
| Expert | 50,000 |
| AI | 100,000 |

Your free Property Usage **resets on the 1st of each month**, and unused usage **doesn't roll over**. Your exact limit is shown on your Property Usage page.

*Note: the Essentials Legacy plan now has a monthly limit of 2,500.

The Property Usage bar turns orange as you get close to your limit and red once you go over.

## Going over your free limit

Once you reach your free monthly limit, you can keep going by using your account credits for each additional property. The cost per property depends on your plan:

| **Plan** | **Cost per property beyond your free limit** |
|---|---|
| Professional | $0.03 |
| Business | $0.02 |
| Expert | $0.015 |
| AI | $0.01 |

For example, on the Business plan, 1,000 properties beyond your free limit costs $20. See [Buying Credits](https://intercom.help/reisift/en/articles/4637023-buying-credits) to add credits to your account.

*Note: the Essentials Legacy plan cost per property beyond your free limit is $0.05 per record.

Customers get an email when they’re close to their limit, when they’ve run out, every time auto top-up charges them, and when a payment fails.

## Who can manage Property Usage settings

The following roles can purchase credits and change auto top-up and auto-use settings:

- Account Owner (Sensei)
- Super Admin
- Admin

## Auto top-up and auto-use

Under the **Settings → Credits** tab, you can opt to:

- **Auto top-up:** automatically buys more credits when your balance runs low.
- **Auto-use:** automatically applies your credits to the actions you choose once you're past your free limit, so they keep running without interruption.

**Example:** You download 10,000 properties, 100 of them go beyond your free limit, and you only have $1 in credits. With auto top-up and auto-use on, the system buys the credits needed and applies them, so the rest of your records download without interruption.

**Tip:** We recommend turning these on if you use the API or Auto Download from SiftMap, so your workflows aren't paused when you reach your limit.

## What happens when you reach your limit

If you reach your free limit and auto-use is off, or you don't have enough credits and auto top-up is off, actions that use Property Usage are paused until you add credits or your limit resets on the 1st of the month. Everything else in your account keeps working normally.

**For API users:** requests that need Property Usage return 402 Payment Required when you're over your limit and can't cover the overage with credits. Responses that use Property Usage include the amount used, the amount remaining, and whether results were limited.

## Checking your usage

Go to **Settings → Credits** to see:

- Your free monthly Property Usage limit
- How much you've used and how much is left (for example, 2,450 / 10,000 remaining)
- Any usage paid for with credits
- Receipts for credits purchased
- When your usage resets
- Whether auto top-up and auto-use are on

## See exactly where your usage went

Open the usage history to see every action that used Property Usage this month. Each entry shows:

- **Date and time**
- **Property** (for example, 506 Forrest Ct)
- **Action** (for example, SiftMap Property View or API Property Retrieval)
- **Source** (Upload, SiftMap, API, or Automation)
- **User:** the team member or API user responsible
- **Amount used**

**Tip:** If you see more usage than expected, filter the history by Source or User to find which integration or team member was responsible.

In your credit history, charges beyond your free limit appear as **Property usage**, and any refunds appear as **Property usage refund**.

## FAQs

**Does unused Property Usage roll over?**
No. Your free monthly limit resets on the 1st of each month. Credits in your account balance stay there until you use them.

**Does viewing a property in SiftMap use Property Usage if I don't add it?**
Yes. Opening a property detail page uses 1 per property. Browsing the map, filtering, and brief previews are free.

**If I view a property and then add it, am I charged twice?**
No. Adding a property you've already viewed doesn't use another, and you can view it in SiftMap anytime after that at no charge.

**Does uploading a list of properties I already have count?**
No. Only new addresses we enrich count. Updates to existing properties are free.

**Do I need to contact support to go over my limit?**
No. Once you reach your free limit, you can use your account credits at your plan's rate, or turn on auto top-up and auto-use so it happens automatically.

**Does skip tracing or direct mail use Property Usage?**
No. Skip tracing and direct mail don't count toward Property Usage. They continue to use your account credits as usual.

**Why was I charged for SiftMap properties that are already in my account?** Matching depends on the DataSift property ID being on your records. Records added before about January 2026, mostly from older uploads, may not have it, so they’re counted as new. When you add them from SiftMap, they get the latest data and stay up to date from then on.

**If I view a property this month and again in a later month, am I charged twice?** Yes, unless you’ve added it to your account. Views reset on the 1st, and the property’s data may have changed since. Properties you add aren’t charged again.

**How do I keep properties I’ve added up to date?** Turn on Auto Update. It’s **not** on by default, for new or existing accounts.

**Is viewing a property different from adding it?** Yes. A view is when you open a property’s details page. Adding (downloading) properties to your account is listed separately in your usage history. If you view a property and then add it, you’re only charged once.

**Are credits refundable?** No, apart from the automatic upload refunds described above.

### Related Trainings:

[Buying Credits](https://intercom.help/reisift/en/articles/4637023-buying-credits)
[Open API Integration](https://intercom.help/reisift/en/articles/16007533-open-api-integration)
