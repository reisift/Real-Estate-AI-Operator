# Playbooks (AI Operator)

For a customer using several strategies, see the [business setup worksheet](../templates/business-playbook.md). It is an unassigned planning template. Operator chains playbooks using verified results. Apps never invoke one another.

A **playbook** is a workflow an agent runs by calling skills (and optional apps) in order. The schedule lives on the agent. Skills do the work; the playbook decides which ones and what gets posted to the record.

| Playbook | Owner | What it chains |
|---|---|---|
| [underwrite.md](underwrite.md) | Roma | One `underwrite` call: comps + rehab + offer math (+ buyers and PDF on full) → note, tags, PDF on the Sift record |
| [market-analysis.md](market-analysis.md) | Atlas | One `market_analysis` call: weather, counts, value band, unique buyers, Demand Score, farm rank, buy box, then closed-deal or leads overlay when they share them |
| [multi-skip-trace-and-score.md](multi-skip-trace-and-score.md) | Diggs | Owns the selected tracing skills, validator and reconciliation. One property at a time after [provider setup](../guides/SKIP_TRACE_PROVIDERS.md). |
| [default-build.md](default-build.md) | Quinn | Cross-check Default Build boards, tasks, sequences, statuses, filter folders, and custom fields. Create only a missing piece after the operator says yes |
| [bulk-sms.md](bulk-sms.md) | Reed | Atlas hands market criteria to Quinn. Reed follows the SMS skill for an approved preset. SiftSMS handles delivery. Planned and unassigned |
| [email.md](email.md) | Reed | Email a named preset. Atlas market, Quinn preset, SiftEmail campaign after approval, record updated. Not assigned to an agent until the SiftEmail client is live |
| [deep-prospect.md](deep-prospect.md) | Diggs | Research one address already in DataSift. Skip trace if needed, SiftDeep, writeback, PDF on the record. Not assigned until the SiftDeep client is live |
| [first-to-market.md](first-to-market.md) | marketing owner | County pull or SiftMap auto-add onto one preset. Not assigned until the SiftFTM client is live |
| [phone.md](phone.md) | prospecting owner | Call a record on SiftPhone. A person dials. Not assigned until the SiftPhone client is live |

## Marketing across apps

**A Records filter preset is a saved search.** Sources such as SiftFTM, SiftMap auto-add and manual imports create or update records in DataSift. A record appears in every preset whose criteria it meets. Reading a preset leaves the record in place. When facts like contact status or attempt count change, the next search reflects the change.

1. **Choose the strategy once.** The playbook defines the source, eligibility, exclusions, priority, limit, steps and follow-up. For a new market, Atlas uses current market data and passes the criteria to Quinn. For an existing approved strategy, verify and reuse the named preset.
2. **Reuse the existing tools.** Give Quinn's [Records preset skill](../Skills/operations/records-filter-presets/SKILL.md) a folder and one or more `{title, must}` definitions. Check supported fields and counts. Compare the actual filters with `show`, even if the name matches. Preview and approve any change. Use [SiftMap presets](../Skills/operations/siftmap-filter-presets/SKILL.md) for map searches and [the account skill](../Skills/operations/datasift-account/SKILL.md) for shared reads. A new campaign normally changes the playbook inputs. Add a skill only for a missing operation.
3. **Read the current matches each run.** Check every required page. Apply the agreed order, limits, exclusions and duplicate checks before preview. A match authorizes no purchase, write or outbound contact. A schedule can start a review.
4. **Give the app a specific job.** The assigned skill supplies the permitted content or actions. Bind approval to the exact work. Skip newly ineligible targets, never fill gaps from later matches, and refresh the preview for changed instructions. A second channel or a second worker must check pending work and contact restrictions.
5. **Check the result.** Preserve job and record IDs. Use verified events and the permitted DataSift updates to drive the next step. A delayed record update must not allow duplicate contact. Suppress opt-outs immediately. Keep individual replies tied to their existing thread.

Each bolt-on app has its own playbook. An operator can run one and leave the others off. After those pieces operate, a MASTER SETUP playbook can chain them into the full coaching-program business. That master playbook is not written yet.
