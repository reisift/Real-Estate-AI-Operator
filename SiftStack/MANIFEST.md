# SiftStack manifest

Index only. A skill here does not run until it is ported into `Skills/`, given `model.primary` by `scripts/ab_test_skill.py --apply`, and installed with `scripts/install_skill.py`. An app here is a separate machine on the same Fly app, with its own `requirements.txt`, not a skill.

Suggested owner is who it fits. It is not assigned until you install it. Nothing below is on Quinn.

## Playbooks

A workflow an agent runs. It combines skills and apps. One records-page filter preset holds the records. The schedule sits on the agent who owns marketing, not in the app. See `playbooks/README.md`.

| Strategy | Playbook | Where the records come from |
|---|---|---|
| First to market | `playbooks/first-to-market.md` (canonical: repo `playbooks/first-to-market.md`) | Your county, through the scraper app, or SiftMap auto-add (obituaries are the example) |
| Bulk SMS | `playbooks/bulk-sms.md` (canonical: repo `playbooks/bulk-sms.md`) | Records already in the account |
| Email | `playbooks/email.md` (canonical: repo `playbooks/email.md`) | Records already in the account |
| Deep prospect | `playbooks/deep-prospect.md` (canonical: repo `playbooks/deep-prospect.md`) | One address already in DataSift |
| Phone | `playbooks/phone.md` (canonical: repo `playbooks/phone.md`) | Records already in the account |

## Skills

One job. Hand it to an agent. The same skill serves more than one playbook.

| Job | Use | Fits |
|---|---|---|
| Where should we market? | `skills/market-analysis/sift-market-research` | Atlas |
| Which county office has the list? | `skills/market-analysis/first-market-county-data` | Atlas |
| Is this address already in the account? | `clients/datasift_account.py find-record` | any |
| Add a county row, or a batch of SiftMap ids | `clients/datasift_account.py add-property`, `add-from-map` | any |
| Read or change almost anything in the account: counts, presets, lists, tags, tasks, SiftLine, SiftMap filters | `clients/datasift_account.py` | Quinn |
| How many records, how many calls today | `clients/datasift_account.py record-count`, `calls` | any |

Skip trace is DataSift's own skip trace on the records in the preset. It is a job you ask for. It is not a chain.

`first-to-market-chain`, `account-setup-chain`, `best-lists-chain`, and `team-performance-chain` are the old writeups that bundled a strategy with every job. The playbook and the skill stay separate.

## Apps

Build a new app with `guides/HOW_TO_CREATE_AN_APP.md`. Each app ships `API.md` and a Python client. Copy that client into the employee repo `clients/` folder. Prefer a separate project folder, added to the workspace. Index: `apps/START_HERE.md`.

| App | What it is |
|---|---|
| `apps/SiftFTM` | SiftFTM. The first-to-market app: the page of runs, its own Supabase project, its own Fly app. County scripts stay in `src/`. Follow `SETUP.md` |
| `apps/SiftDeep` | FastAPI dashboard and job queue. Research adapters pending. Results return to Operator. See `START_HERE.md` |
| `apps/SiftSMS` | FastAPI SMS simulation only. No live sends. See `START_HERE.md` |
| `apps/SiftEmail` | FastAPI email simulation only. No list building or live sends. See `START_HERE.md` |
| `apps/SiftPhone` | SiftPhone. After `START_HERE.md`, the AI creates the Supabase project, builds the database, then the Fly app. Follow `SETUP.md`. Click-to-call is Settings, Chrome |

## Where the files sit

The rest of the catalog, still in the old folders. Start from the playbook and the skill table above. These are not a second shelf.

| Skill | Path | Fits | Kind | What it does |
|---|---|---|---|---|
| `dream-100` | `skills/market-analysis` | Atlas | skill | Rank records already in the account and attach the top rows to a Dream 100 list. Catalog only until it is ported |
| `first-market-county-data` | `skills/market-analysis` | Atlas | skill | Where a county keeps probate, foreclosure, tax, eviction, and code lists, and how to normalize them. Stops at the raw list |
| `rehab-estimator` | `skills/sales` | Roma | skill | Rehab and wholetail cost estimate. Live port is `Skills/rehab-estimator` |
| `real-estate-comping` (live) | `Skills/real-estate-comping` | Roma | skill | SiftMap three-stage comps (ARV / as-is / wholesale). Class skill, not catalog |
| `comp-package` | `archive/skills/sales` | — | archived | Old boundary + Zillow package. Optional unlocks on live comps instead |
| `real-estate-comping` (legacy) | `archive/skills/sales` | — | archived | Older two-bucket catalog copy |
| `mls-offer-engine` | `skills/sales` | Roma | skill | Cash and creative offers on active MLS listings |
| `deal-desk-dispo-chain` | `skills/sales` | Roma | chain | One hot lead through comps, rehab, and a buyer |
| `dispo-deal-blast` | `skills/sales` | Roma | skill | Drafts the buyer text from deed history. Sending is the SMS app |
| `text-touch-builder` | `skills/sales` | Roma | skill | Drafts a four-text sequence. Sending is the SMS app |
| `cold-call-coach` | `skills/sales` | Roma | skill | Grades cold calls. SiftPhone does not record calls yet |
| `lead-manager-coach` | `skills/sales` | Roma | skill | Grades lead-manager calls. SiftPhone does not record calls yet |
| `closer-coach` | `skills/sales` | Roma | skill | Grades closing calls. SiftPhone does not record calls yet |
| `contractor-call-sheet` | `skills/sales` | Roma | skill | One-page call sheet from a vendor directory |
| `buyer-prospector` | `skills/research` | Diggs | skill | Buyer list for a county. The nationwide CSV was left out |
| `deep-prospecting` | `skills/research` | Diggs | skill | Heir research. SmartSkip, obituary pass, Tracerfy, Trestle. The independent queue is `apps/SiftDeep`. Operator owns writeback |
| `probate-property-finder` | `skills/research` | Diggs | skill | Parcel for a named decedent. A browser step waits on the scraper app |
| `estates-heirs-chain` | `skills/research` | Diggs | chain | Deceased owner through property, heirs, and contacts |
| `phone-validator` | `skills/research` | Diggs | skill | Trestle phone scores, then DataSift phone tags |
| `caller-reputation-monitor` | `skills/operations` | Quinn | skill | Watches caller IDs for spam labels. Not wired |
| `team-hiring` | `skills/operations` | Quinn | skill | Roles, posts, interviews, onboarding for a remote acquisitions team |
| `team-performance-chain` | `skills/operations` | Quinn | chain | What the team did, from DataSift, plus coaching and hiring |
| `candidate-intake` | `skills/operations` | Quinn | skill | Applicants into one scored sheet |
| `vendor-directory-builder` | `skills/operations` | Quinn | skill | Vetted local contractors and trades |
| `playbook-creator` | `skills/operations` | Quinn | skill | SOPs and playbooks from a transcript or a walkthrough |
| `inbound-attribution` | `skills/marketing` | New hire (marketing) | skill | Which channel brought each inbound seller lead, and what each channel really costs |
| `local-seo-engine` | `skills/marketing` | New hire (marketing) | skill | Local search checks on the company's own site and Business Profile |
| `local-rank-grid` | `skills/marketing` | New hire (marketing) | skill | Google Maps rank across the service area, one search per grid point. Needs a SerpApi key |
| `seller-google-ads` | `skills/marketing` | New hire (marketing) | skill | Google search ads for seller leads, planned as a file. It never touches an ad account |
| `seller-meta-ads` | `skills/marketing` | New hire (marketing) | skill | Facebook and Instagram seller lead ads inside the Housing category, planned as a file |
| `seller-content-engine` | `skills/marketing` | New hire (marketing) | skill | A month of videos, Shorts and Business Profile posts for a local home buyer, planned on paper |

## Apps

| App | Status | What a student does |
|---|---|---|
| `apps/SiftSMS` | Standalone | FastAPI SMS simulation only. No live sends. See `START_HERE.md` |
| `apps/SiftEmail` | Standalone | FastAPI email simulation only. No list building or live sends. See `START_HERE.md` |
| `apps/SiftPhone` | Own repo | Finish `START_HERE.md`, then ask the AI to set it up. Supabase project, then the database, then the Fly app. DataSift key and Twilio key in Connections. Call-coaching skills still wait on recordings |
| `apps/SiftFTM` | Own Fly app | SiftFTM. Finish `START_HERE.md`, then ask the AI to set it up. Supabase project, then the database, then the page, then the Fly app. The county pull posts each run to that page |
| `apps/SiftDeep` | Standalone | FastAPI dashboard and job queue. Research adapters pending. Results return to Operator. See `START_HERE.md` |

## Keys

`python scripts/catalog_doctor.py` reads `.env` and reports which names are set. It never prints a value. Every skill that talks to DataSift reads `DATASIFT_API_KEY`.
