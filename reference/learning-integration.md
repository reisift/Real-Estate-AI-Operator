# Learning in chat

`app/lesson_chat.py` connects `app/learning.py` to the operator's text conversation. `app/runner.py` calls it. The stores are described in `reference/learning.md`.

## Who is authorized

The sender is the user ID the Discord or Slack gateway supplies. `LEARNING_REVIEWERS` maps that ID to reviewer names:

```
LEARNING_REVIEWERS=123456789012345678=Operator;234567890123456789=Sales lead
```

Unset or malformed, it authorizes nobody. `LEARNING_ACTOR` is for the local command only. A model cannot name the sender or the reviewer.

## Tools

- `propose_lesson` and `list_lesson_proposals` follow `update_brain` on text turns and run inline. They are refused on private, managed, status, feedback, voice, handoff, correction and rerun turns. Lookup limits and guidance-only turns hold them back like `update_brain`.
- A proposal from the designated reviewer gets an approval question. From anyone else it waits in the inbox, and the reviewer can ask later to review the next pending lesson.
- Only the designated reviewer can list that employee's pending lessons.
- Chat cannot cite verified outcomes. That collection stays disabled.

## Deciding a lesson

The runtime records the proposal as a preview in the existing approval path (`app/jobs.py`). The question shows the exact lesson, audience, reason and evidence. It counts only after it is delivered.

- A yes is read by `jobs.check_write_approval`. "Remember it" and "approved" also count for lessons.
- A no has to be the whole reply, such as "no", "decline" or "don't save it". Anything mixed leaves the lesson pending.
- The runtime settles the answer when it arrives. No model tool can approve or decline.
- The question is bound to the sender, company, stable employee id, reviewer, connection and the proposal's fingerprint. All are checked again before deciding.
- One lesson is asked about at a time. A lesson is not asked about while another change waits for approval, and a later change preview replaces an open lesson question.

A proposal made in chat keeps the account and connection it came from. It is hidden and cannot be decided in chat on another connection.

## Access after a lesson is shown

`app/lesson_access.py` holds the one check. A turn that shows lesson text records who saw it: the user, the reviewer role, the employee and its stable id, the company, and the DataSift account and connection. Each is checked separately. For a proposal from someone without reviewer authority, the role is empty and only that sender's own text is covered.

The record travels with the task into its branches, handoffs, repeats, parked work and later turns that read it as history or saved context. It is checked again before delivery, before each part of a delivery and on every retry. When any part changed, the whole answer and its question are replaced by a short notice, and later turns leave that text out. Messages already posted stay where they are.

## Company at intake

Intake records the company on every message. Branches, handoffs and retries keep it. Before a proposal, a listing, a decision or a direct save, it must match the company configured now. Work from another company, or with no company recorded, reads no learned facts or lessons and saves nothing. Ordinary chat still answers. Parked work whose saved prompt came from another company is withheld.

## Direct facts

`update_brain` saves only when the whole message is an explicit request, such as `Remember that <fact>` or `Save to the brain: <fact>`. The sender must hold the `Operator` role or be that employee's reviewer. The saved text is the operator's own. Quotes, questions, conditions, reworded facts and scheduled runs save nothing.

One instruction saves once per company, in `kv_state` and in the Markdown mirror, however often the tool or the task runs. A later message with the same words is a new instruction.

## Release

Stage `LEARNING_REVIEWERS` before rollout. After release, check an authorized yes, a decline and an unauthorized attempt in chat.

## Tests

`python scripts/test_lesson_chat.py`. With `TEST_PG_URL` set to a disposable loopback database, the same cases also run on Postgres.
