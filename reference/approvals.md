# Who approves what

Every write and every paid pull needs the operator's yes. This page says what counts as that yes, and where the code checks it. Read it before you reuse this execution path in another product.

| Action | What counts as approval | Checked in |
|---|---|---|
| Change a tag, list, preset, board, field, status or sequence | A later message that is nothing but a yes to the preview, in any wording, or a yes to named parts of it. Anything else in it ("but make it $150,000", "as a draft", "for the other filter") saves nothing and needs a new preview and a new yes. The kind of thing they name has to match too: "save the tag" never saves a preset, and with a folder and a tag waiting it saves only the tag. A type and a name said together have to be the same thing: "the tag Bravo" saves nothing when Bravo is a list, and one mismatch holds the whole reply. So do the action and its direction: with a rename from Warm Leads to Hot Leads waiting, "create it", "rename Past Clients" and "rename Hot Leads to Warm Leads" save nothing, while "save it" approves whatever the preview shows. The number has to match as well: "both" with three waiting saves nothing, and so does "save 0 tags". So does a name that fits two of the changes: with a tag Alpha and a list Alpha waiting, "save Alpha" saves nothing, not even other things named with it, and the agent asks "Do you mean the Alpha tag, the Alpha list, or both?" The answer has to be a full yes too: "Yes, save the Alpha tag." or "Yes, save the Alpha list." A short answer like "the tag", "Bravo" or "all three" saves nothing, even right after the question. "Yes, save both." works when those two are all that's waiting; otherwise they name each one. Each time, the agent asks which ones, and the preview keeps waiting. The change sent has to be the one previewed | `app/jobs.py` `check_write_approval`, `clients/datasift_account.py` `_write` |
| Delete, or anything that can't be undone | The confirm code from its own preview, on a later message | `Account.run` |
| Paid property detail over the employee's limit | The confirm code, or the operator approving usage | `Account.detail_budget`, `Account.run` |
| A batch | A later message that is nothing but a yes to the whole plan, or its code. Anything else in it ("just the first ten", "run it by the team") starts nothing. One message starts one plan; with two waiting, only a code picks one. A different amount is a new plan and a new yes | `app/batch.py` `_consents`, `approval_problem`, `start` |
| Turn a sequence on | Its own preview and yes. A new one is always saved off | `clients/datasift_account.py` |
| Comps or rehab note on a record | The operator asking for that post, for that address, in the same message | `app/jobs.py` `approvals` |
| **Underwrite, buyer list** | **The request itself** (below) | `app/jobs.py` `direct_grants` |
| Anything on a schedule | Nothing does. Scheduled runs can't write or spend | `app/runner.py` |
| A teammate's request or handoff | Nothing does. It carries no permission | `app/jobs.py` `scoped_args`, `direct_grants` |

## The one that's different: underwrite

Asking Roma to underwrite an address, in the operator's own words, approves two things at once: spending property usage on the comps, and posting the note, the tags and (on full) the PDF to that record. "Don't post" or "don't spend" in the same message holds that part back. Asking for a buyer list approves its paid opens and posts nothing to DataSift.

That fits one company running its own team, where the person asking owns the account and the bill. `assignments:` still wins: `writes: false` or a lower `paid_opens_per_pull` holds whatever the message says.

**In a product where the person asking may not be the person who pays or owns the record, don't carry this over.** Require a separate approval for the spend and for each write: the note, the tags and the PDF. The boundary is `direct_grants` in `app/jobs.py`. It turns the request into two grants, `commit_map` (spend) and `post` (write). Its callers are `app/runner.py`, when the tool is called, and `branch` and `run_skill_job` in `app/jobs.py`, when the job is queued and again when it runs. To separate them:

1. Return no grants from `direct_grants` for a request that only asks for the numbers.
2. Preview each write with its exact content, and approve each one through the same path a tag or list change uses.
3. Split `post`. It covers the PDF, the note and the tags together today.

Nothing here changes how this starter works now.
