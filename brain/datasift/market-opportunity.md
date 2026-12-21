---
type: concept
created: 2026-12-20
updated: 2026-12-20
tags: [market opportunity, doors per deal, distressors, combinations]
see_when:
  - market opportunity report
  - market opportunity
  - opportunity report
  - market activity report
  - distress inventory
  - combination matrix
  - deeper doors
  - single distressor
  - single distressors
  - doors per deal
  - doors to deal
  - what exists now
  - cost to compete
---
# Market opportunity and deeper doors to deal

See also [[datasift/methodology-market-analysis]], [[datasift/closed-deal-alignment]], [[datasift/features/market-research/index]], [[datasift/features/ai-scores/index]].

A market opportunity report is a county canvas with three questions on one page:
1. **What exists now.** Current residential inventory, equity, distressor singles, and the combination matrix.
2. **What actually sold.** Investor purchases in the Sold Properties window, where demand landed by distressor, and whether the off-market investor score concentrated those sales.
3. **Where to point marketing.** Singles and combinations ranked by doors per deal.

It sits next to the ZIP farm. The farm says where to hunt. This report says which lists inside that county take the fewest doors. After a farm exists, run the same breakdown inside those ZIPs and the buy box.

This report is not a live Atlas skill yet. Answer the questions from Market Finder, Sold Properties, and SiftMap counts. Do not invent a nine-page PDF, a score histogram, or a doors-per-deal number the pull did not return.

## Property type
Ask single family only when they did not name a type. A county opportunity report that has to match a residential investor mix uses single family, townhouse, and mobile home, and leaves condos and land out. Say the mix on the first line. Do not add condos unless they ask.

## What exists now
Count current properties of that type in the county. Then count each distressor as a **single**: houses that carry that flag, whether or not other flags sit on the same house. Then build the combination view: singles, pairs, and the stacks that actually exist.

Signals overlap. An obituary house is often also tax delinquent, senior, or free and clear. A heatmap of score by signal shows where that signal's houses land. It does not prove the signal alone moved the score.

Tax delinquent is the recent-delinquent flag. Free and clear is 100% equity. High equity and free and clear do not sit on the same house. Never stack them as a combination.

## What actually sold
Sold Properties, investor sales, available months, same type and county. For each single and each combination that sold, count investor deals. Sale-time distressors live here. Today's SiftMap flags describe the owner after the sale, so they are the wrong numerator for "this list produced the deal."

The off-market investor score at sale is the proof check: investor share of sales should rise as the score band rises. Homes per investor deal is current inventory in a score band divided by investor purchases in that band. That is cost to compete, not doors per deal on a distressor list.

## Deeper doors to deal
Doors per deal = current list size ÷ investor deals in the window for that **same** list. Lower is better.

A deeper pass ranks:
- Every **single** distressor, as a list on its own.
- Every **combination** that has inventory or sales, including pairs and larger stacks.
- Each list's doors per deal as a list on its own.

The live Doors to Deal skill is the short version: exact combinations that already sold, those flags and no others, county and ZIP need more than 5 sales, single family only, one-sentence reply. A deeper pass still reports the singles the short rank can hide, and the pairs that have doors left even when few sold.

When lists are worked in order, a later rung should count only the deals the earlier lists missed. Still show that list's own doors per deal, because that is the answer to "is this list worth marketing by itself?"

County and ZIP ranks need enough sales to mean something. A list with only a handful of properties left is not a place to put a budget, even if its doors per deal looks perfect.

## Durable and transient flags
Notice of default, notice of foreclosure, lis pendens, and bankruptcy often clear when the house sells. Their current list is a small in-flight pipeline, so doors per deal looks artificially tiny. Those lists are a pre-foreclosure play. Do not crown them as the curative recommendation.

Durable signals persist: tax delinquent, estate, pre-probate, senior, equity, absentee, out of state, vacant. A curative recommendation pairs a title-cloud signal with a durable equity or ownership signal, and leaves transient foreclosure-process flags out.

## Obituary
Obituary often shows almost no closed investor deals in the sold window. That is not proof the market ignored them. The flag often flips once probate files, and the sold model may not carry obituary the same way. Treat obituary as a leading signal: single owner on deed, no probate filed yet, and the subset stalled six months or more. Do not rank obituary by doors per deal.

## After the farm
1. Finish the ZIP farm and the buy box.
2. Inside those ZIPs, count current singles and combinations.
3. Count Sold Properties investor deals on those same singles and combinations.
4. Rank doors per deal. Separate durable lists from transient foreclosure lists.
5. If they shared closed deals, say which of those lists their closings actually came from, and which high-demand lists they are not working.

Copy the counts. Name the window, the type, and any list that could not be counted.
