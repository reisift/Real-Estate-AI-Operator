# Skills (canonical)

Canonical skill source of truth. Install onto an agent with:

```text
python scripts/install_skill.py <skill> <agent>
```

Installed copies stay flat under `agents/<agent>/.claude/skills/<skill>/` (runtime looks there by skill name). Category folders here are for humans browsing the catalog.

**New skill:** copy `templates/skill/` (a working read-only skill: `SKILL.md`, script, adapter text, A/B cases with `args`, `result` and `checks`, a sample offline test and a synthetic fixture; `scripts/test_skill_template.py` proves it offline). Then follow the one checklist at the end of [`guides/HOW_TO_CREATE_A_SKILL.md`](../guides/HOW_TO_CREATE_A_SKILL.md).

Each folder has a `skill.yaml` manifest written from its code (`python scripts/skill_manifest.py <skill>`; `install_skill.py` does it for you). Don't edit it by hand.

## Categories

| Folder | What lives here |
|--------|-----------------|
| `marketing/` | Lists, doors, inventory, market targeting |
| `sales/` | Comping, rehab, buyers, lead management, hygiene / pipeline QA |
| `research/` | Record lookup, OSINT / skip-style enrichment |
| `operations/` | Shared account / CRM tooling the team scripts call |

## Map

| Skill | Category | Typical owner |
|-------|----------|---------------|
| `market-weather` | marketing | Atlas |
| `property-counts` | marketing | Atlas |
| `unique-buyers` | marketing | Atlas |
| `value-band` | marketing | Atlas |
| `demand-score` | marketing | Atlas |
| `farm-rank` | marketing | Atlas |
| `market-analysis` | marketing | Atlas |
| `buy-box` | marketing | Atlas |
| `closed-deal-overlay` | marketing | Atlas |
| `leads-overlay` | marketing | Atlas |
| `doors-to-deal` | marketing | Atlas |
| `real-estate-comping` | sales | Roma |
| `rehab-estimator` | sales | Roma |
| `siftmap-buyer-finder` | sales | Roma |
| `underwrite` | sales | Roma |
| `lead-management-kpi-qa` | sales | Roma |
| `acq-hygiene-audit` | sales | Roma |
| `lm-hygiene-audit` | sales | Roma |
| `datasift-record-lookup` | research | Diggs |
| `datasift-account` | operations | **shared — every agent** |
| `records-filter-presets` | operations | Quinn |
| `siftmap-filter-presets` | operations | Quinn |
| `account-tags` | operations | Quinn |
| `account-lists` | operations | Quinn |
| `task-presets` | operations | Quinn |
| `siftline` | operations | Quinn |
| `custom-fields` | operations | Quinn |
| `account-statuses` | operations | Quinn |
| `sequences` | operations | Quinn |
| `kpi-engine` | operations | Quinn |

Path helper: `scripts/skill_paths.py` (`find_skill_dir`, `iter_skill_dirs`).
