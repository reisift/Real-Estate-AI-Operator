# Shared documentation (all AI employees)

Every agent (**Atlas, Diggs, Reed, Roma, Quinn**, and any you add) should treat this folder as the **team library**. Skills add playbooks; this folder holds **shared product docs** everyone must follow.

| Doc | What it is |
|-----|------------|
| [`datasift-api.md`](datasift-api.md) | The single DataSift reference — portal URL, auth via env secrets, rules for all agents |
| [`siftmap-filters.md`](siftmap-filters.md) | SiftMap filter keys. Saved filters are a flat list; there are no SiftMap folders |
| [`records-filters.md`](records-filters.md) | Records-page filter keys, plus Filter Presets folder names and the folder create call |
| [`siftline.md`](siftline.md) | Boards, cards, and captured phase routes |
| [`custom-fields.md`](custom-fields.md) | Field groups, field types, options |
| [`statuses.md`](statuses.md) | Property statuses vs global buckets |
| [`sequences.md`](sequences.md) | Sequence folders, triggers, conditions, actions |
| [`approvals.md`](approvals.md) | What counts as the operator's yes for each write or paid pull, and where it's checked |
| `skill-tests.yaml` | The offline tests each skill has to pass before `scripts/assignments.py accept` locks it |
| [`models.md`](models.md) | Which LLM runs each skill. Artificial Analysis picks, OpenRouter, A/B rule |
| [`cost-savings.md`](cost-savings.md) | Savings table: each skill's A/B winner vs Claude, auto-updated by `--apply` |
| [`API_KEYS_AND_SECRETS.md`](../guides/API_KEYS_AND_SECRETS.md) | Where keys live (Fly / `.env`) |

**Live skills:** the table in [`AGENTS.md`](../AGENTS.md); `python scripts/check.py` counts what's installed.

**Rule:** Always pull fresh endpoint info from the official DataSift developer portal before touching the API. Don't invent endpoints.

**Official DataSift developer portal:** https://developers.datasift.ai/
