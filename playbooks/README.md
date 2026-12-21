# Playbooks (AI Operator)

A **playbook** is a workflow an agent runs by calling skills (and optional apps) in order. The schedule lives on the agent. Skills do the work; the playbook decides which ones and what gets posted to the record.

| Playbook | Owner | What it chains |
|---|---|---|
| [underwrite.md](underwrite.md) | Roma | Comps + rehab (+ buyers on full) → summary or PDF on the Sift record |
| [market-analysis.md](market-analysis.md) | Atlas | Weather, counts, unique buyers, value band, Demand Score, farm rank, buy box, then closed-deal or leads overlay when they share them |

Catalog strategies that are not yet ported still live under `SiftStack/playbooks/`.
