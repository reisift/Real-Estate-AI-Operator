# SiftStack manifest

Index only. A skill here does not run until it is ported into `Skills/`, given `model.primary` by `scripts/ab_test_skill.py --apply`, and installed with `scripts/install_skill.py`. An app here is a separate machine on the same Fly app, with its own `requirements.txt`, not a skill.

Suggested owner is who it fits. It is not assigned until you install it. Nothing below is on Quinn.

## Playbooks

The strategy. One records-page filter preset holds the records. You point skills at that preset. See `playbooks/README.md`.

| Strategy | Playbook | Where the records come from |
|---|---|---|
| First to market | `playbooks/first-to-market.md` | Your county, through the scraper app, or SiftMap auto-add (obituaries are the example) |
| Bulk SMS | `playbooks/bulk-sms.md` | Records already in the account |
| Email | `playbooks/email.md` | Records already in the account |

## Skills

One job. Hand it to an agent. The same skill serves more than one playbook.

| Job | Use | Fits |
|---|---|---|
| Where should we market? | `skills/market-analysis/sift-market-research` | Atlas |
| Which county office has the list? | `skills/market-analysis/first-market-county-data` | Atlas |
| Is this address already in the account? | `clients/datasift_data.py in-account` | any |
| Add a county row, or a batch of SiftMap ids | `clients/datasift_data.py add-one`, `add-bulk` | any |
| Build the records preset, or a SiftMap filter with auto-add | `clients/datasift_account.py` | Quinn |
| How many records, how many calls today | `clients/datasift_data.py record-count`, `calls` | any |

Skip trace is DataSift's own skip trace on the records in the preset. It is a job you ask for. It is not a chain.

`first-to-market-chain`, `account-setup-chain`, `best-lists-chain`, and `team-performance-chain` are the old writeups that bundled a strategy with every job. The playbook and the skill stay separate.

## Apps

| App | What it is |
|---|---|
| `apps/bots-and-scrapers` | The county bot. Used by county first-to-market |
| `apps/sms` | Texts. A person approves every send. Not wired |
| `apps/dialer` | Parked |

## Where the files sit

The rest of the catalog, still in the old folders. Start from the playbook and the skill table above. These are not a second shelf.

| Skill | Path | Fits | Kind | What it does |
|---|---|---|---|---|
| `first-market-county-data` | `skills/market-analysis` | Atlas | skill | Where a county keeps probate, foreclosure, tax, eviction, and code lists, and how to normalize them. Stops at the raw list |
| `comp-package` | `skills/sales` | Roma | skill | Boundary-filtered comps workbook |
| `real-estate-comping` | `skills/sales` | Roma | skill | ARV and comps. Catalog only until it is ported and A/B tested |
| `rehab-estimator` | `skills/sales` | Roma | skill | Rehab and wholetail cost estimate |
| `mls-offer-engine` | `skills/sales` | Roma | skill | Cash and creative offers on active MLS listings |
| `deal-desk-dispo-chain` | `skills/sales` | Roma | chain | One hot lead through comps, rehab, and a buyer |
| `dispo-deal-blast` | `skills/sales` | Roma | skill | Drafts the buyer text from deed history. Sending is the SMS app |
| `text-touch-builder` | `skills/sales` | Roma | skill | Drafts a four-text sequence. Sending is the SMS app |
| `cold-call-coach` | `skills/sales` | Roma | skill | Grades cold calls. Needs recordings from a dialer. The dialer app is parked |
| `lead-manager-coach` | `skills/sales` | Roma | skill | Grades lead-manager calls. Dialer is parked |
| `closer-coach` | `skills/sales` | Roma | skill | Grades closing calls. Dialer is parked |
| `contractor-call-sheet` | `skills/sales` | Roma | skill | One-page call sheet from a vendor directory |
| `buyer-prospector` | `skills/research` | Diggs | skill | Buyer list for a county. The nationwide CSV was left out |
| `deep-prospecting-v5` | `skills/research` | Diggs | skill | Current heir research. SmartSkip, obituary pass, Tracerfy, Trestle. Not the county scraper |
| `deep-prospecting-v4` | `skills/research` | Diggs | skill | Older. Use v5 |
| `deep-prospecting` | `skills/research` | Diggs | skill | Older. Use v5 |
| `probate-property-finder` | `skills/research` | Diggs | skill | Parcel for a named decedent. A browser step waits on the scraper app |
| `estates-heirs-chain` | `skills/research` | Diggs | chain | Deceased owner through property, heirs, and contacts |
| `phone-validator` | `skills/research` | Diggs | skill | Trestle phone scores, then DataSift phone tags |
| `caller-reputation-monitor` | `skills/operations` | Quinn | skill | Watches caller IDs for spam labels. Dialer is parked |
| `team-hiring` | `skills/operations` | Quinn | skill | Roles, posts, interviews, onboarding for a remote acquisitions team |
| `team-performance-chain` | `skills/operations` | Quinn | chain | What the team did, from DataSift, plus coaching and hiring |
| `candidate-intake` | `skills/operations` | Quinn | skill | Applicants into one scored sheet |
| `vendor-directory-builder` | `skills/operations` | Quinn | skill | Vetted local contractors and trades |
| `playbook-creator` | `skills/operations` | Quinn | skill | SOPs and playbooks from a transcript or a walkthrough |

## Apps

| App | Status | What a student does |
|---|---|---|
| `apps/sms` | Not wired | Pick a provider (Smarter Contact or Twilio). The agent drafts. A person approves every send. The four employees are not on the text thread |
| `apps/dialer` | Parked | Do not set this up. A softphone may replace it. Call-coaching skills wait on it |
| `apps/bots-and-scrapers` | Not wired | Another machine on the same Fly app. An AI session may write the Python once for a county site. After that the script just runs. No agent in the loop |

## Keys

`python scripts/catalog_doctor.py` reads `.env` and reports which names are set. It never prints a value. Catalog skills that talk to DataSift look for `REISIFT_API_KEY`. The class skills look for `DATASIFT_API_KEY`. Put the same Open API key in both.
