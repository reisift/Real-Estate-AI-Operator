# Playbooks (AI Operator)

A **playbook** is a workflow an agent runs by calling skills (and optional apps) in order. The schedule lives on the agent. Skills do the work; the playbook decides which ones and what gets posted to the record.

| Playbook | Owner | What it chains |
|---|---|---|
| [underwrite.md](underwrite.md) | Roma | One `underwrite` call: comps + rehab + offer math (+ buyers and PDF on full) → note, tags, PDF on the Sift record |
| [market-analysis.md](market-analysis.md) | Atlas | One `market_analysis` call: weather, counts, value band, unique buyers, Demand Score, farm rank, buy box, then closed-deal or leads overlay when they share them |
| [default-build.md](default-build.md) | Quinn | Cross-check Default Build Lead Management presets. Create only a missing piece after the operator says yes |
| [records-preset-pipelines.md](records-preset-pipelines.md) | Quinn | Names folders and presets. Quinn creates missing tags/lists, then Records folders and presets |

Catalog strategies that are not yet ported still live under `SiftStack/playbooks/`.
