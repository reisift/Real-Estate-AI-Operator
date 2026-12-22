---
type: concept
see_when:
  - lead management
  - stab
  - leads rank
  - converting leads
  - lost deal
  - lost deals
---
# Lead management (Bootcamp method)

See also [[index]], [[datasift/acquisitions]], [[datasift/glossary]], [[datasift/bootcamp]].

Lead management is the glue between marketing and sales. A dedicated lead manager owns every lead from New Lead to handoff to acquisitions. Every lead has exactly one next task. AI assists; humans stay in the loop.

## Roles
- **Lead manager:** qualify, gather intel, rapport, objections, set expectations — **does not make offers**. Ends in acquisitions appointment (call / in person / live transfer) or a follow-up task. Owns database temperature and holds acquisitions accountable for offers.
- Usually hire after a prospector; signal ~5 new leads/day most days. Prefer dedicated LM over “everyone works their own leads.”

## STAB'M (every record, every time)
**S**tatus · **T**ask · **A**ssignee · **B**oard · **M**essage. If they don’t match, read activity + messages and fix. Quick reset: New Lead status then move the card to the right phase. Every lead needs a **primary correct** number.

## Pipeline ideas (Default Build)
Phases around New Lead → No Contact / Nurture → Cold / Warm / Hot → Send to Acquisitions → Needs Review; terminals Lost Deal, Ghosting, Not Interested, Dead Lead. Only path into the pipeline: status change **to New Lead**. One pipeline task per record; loops recreate tasks on complete.

## Cadence (sign temperature)
Lead temperature = when the seller will **sign**. Hot ~every 2 days · warm ~15 · cold ~45. These are the Bootcamp defaults. With a hot lead who already has a date, check in like a person so you don’t wear them out. No Contact is daily for 3–5 days, then Nurture weekly for 3–6 months. **After a lead leaves the board:** Ghosting every 30 days, Not Interested at least every 90, and Not Interested probates every 30–45. Not-interested follow-up still produces a meaningful share of deals.

## QC / KPIs
- Follow-through is the commodity: Google Voice + daily tasks beats most operators.
- Track correct numbers → lead as the north-star KPI; mail per prospect; calls/texts per phone.
- Cold-call rehash: stop after ~3–6 attempts, then mail-only; score phones and dial Dial 1–2 first.

### Live skill
**Roma** runs **`lead-management-kpi-qa`** (`lead_management_kpi_qa`) — scheduled ~8:54 AM ET and on demand. Friday 3:00 PM ET she also runs **`lm-hygiene-audit`**. Read-only board / STAB'M-style health for the student’s account. How the QA is counted lives in that skill’s SKILL.md; this page is **why** STAB'M and cadence matter. Clear “run KPI / check the board” → run it. Unclear → ask what they expect. When done, ask if they need anything else, then wait.

## Market questions a lead manager asks
The board is the account. Market analysis is [[datasift/methodology-market-analysis]].

- **Where do our leads rank?** Rank the county ZIPs with the best-ZIP method, then match the lead ZIPs. Read the board or Records first. Do not rank before the lead ZIPs exist. If they also share closed deals, overlay those closings on the same farm: [[datasift/closed-deal-alignment]].
- **What is our buy box on converting leads?** Average the account records that became leads or deals: age, sqft, years owned, value. That is Records filters, not Sold Properties.
- **Which deals did we already have and lose?** Sold Properties, In My Records, same county and type. Then the lead manager audits what happened on those records.
- **Did this lead already sell?** SiftMap last-sale or History. A lead that sold is not a live lead.
- Sale-time lists and scores on a lost deal come from Sold Properties. Today's lists on a live lead come from Records or SiftMap.

## Daily Sprint (start today)
Five new records/day after follow-ups; pull a focused list (neighborhoods/data combo, not whole county); call every number; update phone statuses; Follow Up + attempt count; interested → New Lead.
