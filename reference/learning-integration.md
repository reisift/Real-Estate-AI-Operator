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

## Direct facts

`update_brain` saves only when the whole message is an explicit request, such as `Remember that <fact>` or `Save to the brain: <fact>`. The sender must hold the `Operator` role or be that employee's reviewer. The saved text is the operator's own. Quotes, questions, conditions, reworded facts and scheduled runs save nothing.

## Tests

`python scripts/test_lesson_chat.py`. With `TEST_PG_URL` set to a disposable loopback database, the same cases also run on Postgres.
