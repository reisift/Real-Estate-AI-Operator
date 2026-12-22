---
type: concept
see_when:
  - acquisitions
  - acquisition
  - make an offer
  - making offers
  - offer follow up
  - offer follow-up
  - offers
  - under contract
  - underwriting
  - underwrite
  - comping
  - comps
  - arv
  - rejected offer
  - hire acquisitions
  - send contract
---
# Acquisitions (Bootcamp method)

See also [[index]], [[datasift/lead-management]], [[datasift/glossary]], [[datasift/features/siftmap/index]].

Acquisitions turns a qualified lead into a signed contract. The job is small on purpose: take the handoff, make the offer, log it, follow up, send signed deals to transactions, and send stalled leads back. If one thing matters most, it's that people get offers.

## The role
- **Only acquisitions states the number.** A lead manager may know it. Acquisitions says it and sends the contract.
- Help and listen first. Explain how you got the number. Offer more than one way when it fits: cash, terms, or listing with an agent.
- Know the exits (wholesale, flip, rental, terms), rough repair costs, and what buyers are paying nearby. Then you can do the math while you're on the call.
- **A person makes the offer.** AI can pull comps, draft notes and remind you. It doesn't make offers or talk to sellers.

## The board
| Phase | What happens | Follow-up |
|---|---|---|
| Appointment / Make Offer | New from lead management | Same day |
| No Contact Make Offer | Can't reach the seller | Daily, up to about 10 tries or two weeks. Then send it back |
| Offer Follow Up | No clear yes or no | Every 2 days |
| Offer Rejected | Said no to the number | About every other day for a week. Then send it back |
| Offer Accepted | Said yes out loud | Send the contract the same day |
| Under Contract | Signed | Goes to the Transactions board |
| Send Back to Lead Management | Not ready | Lead manager requalifies |
| Referred Lead, Lost Deal | Going another way | Card leaves the board |

These come from the Bootcamp, and any team can change them. A new account's Rejected Offer Follow-Up task may be set to repeat every 30 days. To work it the Bootcamp way, change that preset under Events.

## One lead, start to finish
1. Check **STAB'M**: status, task, assignee, board, messages.
2. Read the message board, custom fields and activity log before you call.
3. Call. Comp while you talk.
4. **Add New Offer** on the record: amount, status, notes. Log soft offers and ranges too.
5. Finish the task, then move the card.
6. Signed? Update the offer, add the deal type and expected profit, move to Under Contract, and tell the seller who will call next.

Work what's overdue, then what's due today. A new offer comes before everything but a booked appointment.

**Roma** runs **`acq-hygiene-audit`** Friday 3:05 PM ET and on demand. Read-only. It checks status, task, and whether the record has an offer that matches the phase, or whether an offer was ever logged. Make Offer with no offer is expected.

## Getting to the number
**How you plan to sell it sets the price.** Wholesale, flip and rental buyers each pay something different for the same house.

1. **What are flippers paying?** In SiftMap, draw around the neighborhood, pick the same property type and value range, and filter for flips sold in the last six to nine months. Nine months is a SiftMap sales window. Sold Properties cannot do nine months. Open History and take what the flipper paid **before** they sold to the end buyer. That buy is the wholesale number. The resale is ARV. Estimated value is neither. Live pull: Roma **`real-estate-comping`** — [[datasift/methodology-comps]]. Market method: [[datasift/methodology-market-analysis]].
2. **What will it cost to get there?** Rough repairs / CapEx before you lock the offer. Live pull: Roma **`rehab-estimator`** — [[datasift/methodology-rehab]].
3. **Are they still buying?** Look for recent investor purchases at about the same price.
4. **What does it sell for as it is?** Look at last month's regular sales.
5. **Is it a rental area?** Look for absentee owners with three or more properties, and when they bought.

Use three to five comps: same neighborhood, same era, within about 350–400 square feet. Come out with three numbers: wholesale / investor buy, ARV, as-is / rental. Then liens, back taxes, repairs. Offer formula: [[datasift/methodology-offer-math]].

Opening a property in SiftMap that isn't in your account uses 1 property usage. See [[datasift/features/credits-and-usage/index]].

## Following up
- After a no, follow up about every other day for a week. Read the person: sometimes once is enough.
- If they're within about 20% of your offer, try to meet in person.
- Still no? Send it back to lead management. The lead manager asks what happened and decides where it goes.
- If a seller goes quiet, they may be comparing offers or didn't like yours. Try another number, another teammate, or a visit. Still nothing? Cancel the offer with a note and send the lead back. The history stays.
- When prices change, look at old rejected offers again.
- Finishing Send Contract doesn't create another task. Add a **Contract Follow Up** that repeats until it's signed.
- Ask about title, liens and who has to sign **before** the contract. That's where deals fall apart later.

## When to hire
- Wait. The Bootcamp's test is $100,000 a year in real estate and a business that can afford another $60,000 to $150,000.
- A common start is one acquisitions person for every two lead managers. Hire a lead manager before a second closer.
- Promote from inside when you can. A lead manager who qualifies well is often your next closer.

## Numbers to watch
- A typical funnel: **10 leads, 5 conversations, 3 offers, 1 contract.** Yours will differ.
- About 2 new offer leads a day is healthy. One person can handle 30 to 50 calls.
- Every deal on the board has a task. The right number without one is zero.

**Offers getting turned down?** Find out which problem it is. If those houses sold for a lot more than you offered, it's the number. If they sold close to it, it's the conversation. If there aren't enough offers to tell, look at contact rate first.

## Keep it clean
Never send a contract you don't intend to close. Be honest about what you're doing with the house. Rules for wholesaling, contracts and foreclosure help differ by state, so have a local real estate attorney check your paperwork.
