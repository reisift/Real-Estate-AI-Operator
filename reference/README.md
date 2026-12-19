# Shared documentation (all AI employees)

Every agent (**Atlas, Diggs, Roma, Quinn**) should treat this folder as the **team library**. Skills add playbooks; this folder holds **shared product docs** everyone must follow.

| Doc | What it is |
|-----|------------|
| [`datasift-api.md`](datasift-api.md) | The single DataSift reference — portal URL, auth via env secrets, rules for all agents |
| [`siftmap-filters.md`](siftmap-filters.md) | SiftMap filter keys |
| [`records-filters.md`](records-filters.md) | Records-page filter keys for properties already in the account |
| [`models.md`](models.md) | Which LLM runs each skill. Artificial Analysis picks, OpenRouter, A/B rule |
| [`cost-savings.md`](cost-savings.md) | Savings table: each skill's A/B winner vs Claude, auto-updated by `--apply` |
| [`API_KEYS_AND_SECRETS.md`](../guides/API_KEYS_AND_SECRETS.md) | Where keys live (Fly / `.env`) |

**Live skills:** `Skills/datasift-record-lookup` (Diggs — read-only CRM record lookup).

**Rule:** Always pull fresh endpoint info from the official DataSift developer portal before touching the API. Don't invent endpoints.

**Official DataSift developer portal:** https://developers.datasift.ai/
