---
type: feature
see_when:
  - ai score
  - ai scores
  - predictive
  - visual distress
  - distress score
  - investor score
---
# AI scores and Visual Distress

Map: [[datasift/features/index]]

Scores from 0 to 100 that help you decide who to contact first. They sort your list. They don't promise a deal.

| Score | What it estimates | Who has it |
|---|---|---|
| Off Market Investor AI | The owner selling directly to an investor | By county, on the AI plan or added through support |
| On Market Investor AI | A listing selling to an investor | AI plan, or add-on |
| Realtor AI | The owner selling through an agent | AI plan, or add-on |
| Visual Distress | How worn a house looks from the street | All plans, pay per property |

## Good to know
- Build your buy box first, then add the score. A score on the wrong kind of house doesn't help.
- Scores move a little each month. If you want 40 and up, filter for 35 and up.
- Turn on Auto Update to keep scores current on records you already have.
- Check it yourself: Sold Properties shows the score a house had **before** it sold.
- Visual Distress can't score condos, land, or a house with no usable picture. You see the cost before you confirm.

## For the AI team
Companies use the score to order a list they already built, and Sold Properties to check the score houses had before they sold. Teach "buy box first, then the score."

On a sale, `sold-properties` returns `investor_score` on each address and the `investor_score` bands from `insights/`. That is the Predictive AI column's family. Say the number the tool returned. Do not send a score as a Sold Properties filter. The names we tried did not change the sales total. On SiftMap, the off-market score is `investor_off_market_score_min` / `_max` inside `map-search`, and only on the AI plan. `visual-distress` is `POST /api/internal/property/visual-distress/` and spends credits. Preview the price.

<!-- help articles: written by scripts/update_help_center.py -->
## Help articles

- [[datasift/features/ai-scores/ai-powered-prospecting-data|AI Powered Prospecting Data]]
- [[datasift/features/ai-scores/visual-distress-score|Visual Distress Score]]
<!-- end help articles -->
