# Who approves what

Every write and every paid pull needs the operator's yes. This page says what counts as that yes, and where the code checks it. Read it before you reuse this execution path in another product.

| Action | What counts as approval | Checked in |
|---|---|---|
| Change a tag, list, preset, board, field, status or sequence | A yes on a later message, after the preview. The change sent has to be the one previewed | `app/jobs.py` `check_write_approval`, `clients/datasift_account.py` `_write` |
| Delete, or anything that can't be undone | The confirm code from its own preview, on a later message | `Account.run` |
| Paid property detail over the employee's limit | The confirm code, or the operator approving usage | `Account.detail_budget`, `Account.run` |
| A batch | A later message that is nothing but a yes to the whole plan, or its code. Anything else in it ("just the first ten", "run it by the team") starts nothing. One message starts one plan; with two waiting, only a code picks one. A different amount is a new plan and a new yes | `app/batch.py` `_consents`, `approval_problem`, `start` |
| Turn a sequence on | Its own preview and yes. A new one is always saved off | `clients/datasift_account.py` |
| Comps or rehab note on a record | The operator asking for that post, for that address, in the same message | `app/jobs.py` `approvals` |
| **Underwrite, buyer list, market analysis** | **The request itself** (below) | `app/jobs.py` `direct_grants` |
| Anything on a schedule | Nothing does. Scheduled runs can't write or spend | `app/runner.py` |
| A teammate's request or handoff | Nothing does. It carries no permission | `app/jobs.py` `scoped_args`, `direct_grants` |

## The one that's different: underwrite

Asking Roma to underwrite an address, in the operator's own words, approves two things at once: spending property usage on the comps, and posting the note, the tags and (on full) the PDF to that record. "Don't post" or "don't spend" in the same message holds that part back. Asking for a buyer list or a market analysis approves its paid opens and posts nothing to DataSift.

"In the operator's own words" leaves out anything they quoted or pasted: lines starting with `>`, everything after `>>>`, code blocks, and a request or permission in quotation marks, single or double. A quoted request runs nothing. An address or place that only a quote names is asked about first, and one split across a quote doesn't count. "Don't post" and "don't spend" work the other way: they hold back wherever they are, quoted or not.

A refusal asks for nothing. "Don't post the underwrite for 12 Oak St" starts no underwrite, while "Underwrite 12 Oak St but don't post it" runs one and leaves the record alone. Spending and posting are read separately, so holding one back says nothing about the other. When a message brings up posting or usage without clearly saying yes or no ("maybe post it later"), nothing runs and the agent asks.

`app/quotes.py` finds what was quoted. `app/asks.py` works out what they asked for, turned down and limited. The first check, the queued job and the worker all use it for every skill, so a new one doesn't need its own rule.

That fits one company running its own team, where the person asking owns the account and the bill. `assignments:` still wins: `writes: false` or a lower `paid_opens_per_pull` holds whatever the message says.

**In a product where the person asking may not be the person who pays or owns the record, don't carry this over.** Require a separate approval for the spend and for each write: the note, the tags and the PDF. The boundary is `direct_grants` in `app/jobs.py`. It turns the request into two grants, `commit_map` (spend) and `post` (write). Its callers are `app/runner.py`, when the tool is called, and `branch` and `run_skill_job` in `app/jobs.py`, when the job is queued and again when it runs. To separate them:

1. Return no grants from `direct_grants` for a request that only asks for the numbers.
2. Preview each write with its exact content, and approve each one through the same path a tag or list change uses.
3. Split `post`. It covers the PDF, the note and the tags together today.

Nothing here changes how this starter works now.
