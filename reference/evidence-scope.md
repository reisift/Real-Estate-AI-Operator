# Evidence scope

How the runtime decides whose evidence a result is, how much of a list it covers, and what it may show as verified. The shared rules are in `app/evidence.py`, ownership is in `app/origin.py`, and the DataSift-specific reading is in `app/outcomes.py`. Tests are in `scripts/test_outcomes.py`.

These rules cover tracked requests (list combinations and Sold Properties overlap), the work delegated from them, and later turns that are given their results. Other conversations keep their existing behavior.

## Ownership

- Each stamped result carries a scope built from the operator, the account ID on the task when there is one, and a one-way fingerprint of the configured DataSift key. The key itself is never stored.
- The runtime writes the stamp when a read runs. Child jobs inherit the scope of the work that created them.
- The scope is checked again before delegated work starts, when the parent collects a result, when an outcome is settled, and just before delivery. Saved results from another scope are left out of later context, repeats, progress and handoffs.
- Everything derived from sealed work keeps its scope: attached files, parked checkpoints, work added mid-run, direct handoffs, repeated answers and status replies. A correction that drops the tracked outcomes keeps checking the sealed reads it retained. A connection change during a turn withholds that turn.
- Any turn whose model is given protected history, saved facts or progress records that scope on the task (`drew_on`). The runtime decides this from what it supplied, whatever the reply says. The scope passes to later summaries, team discussion, delegated work, handoffs, continuations, reruns of handed-off requests, retries and failures. Work holding it stops before it runs once the scope no longer matches, and the scope is checked again before a brief, a delivery or queued speech goes out. A queued retry that holds only the operator's own words starts over with the protected history left out.
- Because the runtime can't tell which supplied facts a reply used, every later turn in that conversation inherits the scope until the protected answers leave its history. Conversations that were never given protected results, and canned replies, carry no scope.
- A row or parent object that names another account or operator, or rows that name two different accounts, withhold that piece of work. Nothing from it is shown or stored, including quotes and IDs. A chat reply can't clear this.
- Work on the bus only accepts stamped reads. A missing stamp counts as a conflict.

## Coverage

- Counts, contradictions and all-clear verdicts are computed over every applicable row. Trimming happens afterward, for storage and display.
- Only a complete list proves a total or an absence. A list is incomplete when a page is missing or repeated, the total moves, a row can't be read or belongs elsewhere, or the response fills its page without a total.
- A filtered read speaks only for its filter. An empty list of open tasks says nothing about completed tasks.
- Pages already fetched are assembled. The runtime makes no extra requests to complete a list.

## Verified facts

- Reads become typed facts: counts, planned items, recorded events, field values, flags and notes.
- The model's finding selects a fact. The runtime writes the sentence shown and stored. A wrong count, direction, value or date is rejected.
- A completed task proves only that the task was marked complete. Notes are quoted as notes.
- An all-clear shows only the verified basis. Free-text notes support one only when every statement says all is well, because a problem can be worded any way. When other free-text notes were read beside a clean source, the runtime shows that source's basis, says the notes weren't assessed, and doesn't store the result as an all-clear. Model commentary is shown separately and labeled unverified.
- When several records fit one subject, the operator gets one question listing only those records. The answer resumes the same work and reuses finished reads.

## Gaps for a multi-account design

One deployment has one DataSift connection. Supporting several accounts in one deployment needs:

- **Trusted account selection.** Intake sets no `account_id` today. It has to come from authenticated membership and travel with every task, including continuations.
- **A stable account ID.** The fingerprint changes when a key is rotated, so earlier stamped results are withheld after rotation. A stable ID resolved at connection time would survive rotation.
- **Per-connection clients and caches.** The client reads one process-wide key. Market caches, rate budgets and saved team memory aren't scoped per account.
- **Owner fields on rows.** Many DataSift rows carry no account field. Those rows are trusted because of the connection that fetched them.
- **Wider coverage.** Reads in untracked conversations, scheduled skills, batches, approvals and team memory saved during a follow-up aren't stamped. Follow-up answers stored before this dependency was recorded carry no scope. A direct handoff to a teammate checks ownership but doesn't verify findings.
- **Storage boundaries.** Results share one task table. Separate tenants need isolation in storage and in delivery channels.
