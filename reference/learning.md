# Reviewed learning

Five stores stay separate.

| Store | Where it lives | Who can treat it as knowledge |
|---|---|---|
| Approved shared company knowledge | `brain/` pages, plus reviewed company lessons in `kv_state` | Every agent, after review |
| Individual agent knowledge | `agents/<folder>/brain/` and agent-scoped approved lessons | That employee only |
| Proposed lessons | Company-scoped inbox in `kv_state` | Nobody, until a reviewer decides |
| Verified outcomes | Company-scoped outcome rows with a trusted source | Reviewers and the proposing employee |
| Temporary conversation context | The current chat turn | Nobody as durable knowledge |

`scripts/create_agent.py` builds a new employee from `templates/agent/`. It validates the stable id before publishing the hire. A failed creation leaves the existing roster intact. `scripts/init_agent_brain.py` adds a missing identity to an existing employee and leaves configuration alone.

## Review path

An inferred lesson is proposed, then approved or refused. `update_brain` does not publish a model conclusion. An immediate operator fact is saved only when the runtime independently establishes an authorized explicit instruction and the exact content. In chat, `app/lesson_chat.py` builds that instruction from the sender's own message. Without it, `update_brain` declines and the lesson stays unwritten.

A lesson cannot grant a skill, raise spending or change a playbook. Seller details and individual property facts stay on the record. Keep them out of the lesson, the reason and the evidence.

The designated reviewer comes from the employee's current identity file. Listing, tool responses and decisions re-read that file and confirm the folder still holds the proposal's original stable id. A previous reviewer loses access when the reviewer is reassigned. A replaced identity cannot list, approve or refuse the previous employee's proposals. A model-supplied name or a CLI `--reviewer` flag is not authority. A missing or unrelated reviewer sees nothing, including on a rejected retry. Duplicate stable ids close private reads, prompt rendering, proposals and decisions. An identity file that is malformed or lacks a valid `id` or `reviewer` closes them the same way. So does a deleted file when lessons were recorded under it. Only an employee that never had an identity file uses the folder name and the default reviewer. A display rename keeps the same id. In chat, `LEARNING_REVIEWERS` maps the authenticated sender to a reviewer name.

Phone numbers and email addresses stay out of lessons, reasons, evidence and direct Brain facts. Shared privacy checks reject them.

A lesson, reason or evidence that exceeds the length limit is rejected. Approval compares the exact stored lesson. Text is never truncated to make a match.

## Company boundary

Learned facts, the Markdown mirror, proposals, approved lessons, claims and outcomes are company-scoped. Other companies' learned files stay closed even when the filename capitalization changes. Unconfigured local use, with `COMPANY_ID` absent, may fall back to `local`. An explicit blank, reserved `local` or invalid company id fails closed. Legacy `brain:learned` and `brain/learned.md` belong only to that unconfigured local installation.

## Outcomes

Unverified claims stay in a separate store. Verified outcome collection stays disabled until a trusted producer is wired. A missing verification flag is not proof.

## Local review command

`scripts/review_lesson.py` works against durable `DATABASE_URL` storage. Memory mode keeps the queue in the running process, so a separate CLI cannot see it and exits with an explanation. A restart clears an in-memory queue. Postgres storage survives a restart. Set `LEARNING_ACTOR` to decide. Chat never reads `LEARNING_ACTOR`.

How chat proposes and decides lessons is in `reference/learning-integration.md`.
