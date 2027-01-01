# Learning integration patch

This file is for the owner of conversation, approval, dispatch and delegation. Do not treat it as already wired.

`app/learning.py` already proposes, stores, approves and refuses lessons. `update_brain` now declines unless the runtime passes a trusted operator instruction for that exact fact. Chat tools for proposing a lesson stay unwired.

## Required hooks

1. `app/runner.py` `_operator_reply`: after `brain.update_tool`, append `learning.tools(agent)` on operator turns that already receive `update_brain`. Do not add these tools to private, managed or status-only turns.
2. `app/jobs.py` `_INLINE`: add `propose_lesson` and `list_lesson_proposals` so a proposal stays on the turn.
3. `app/runner.py` `_permission`: on a managed read, refuse `propose_lesson` the same way `update_brain` is refused.
4. Prompt text that currently says to call `update_brain` for a durable fact should tell the agent to `propose_lesson` when the fact is an agent conclusion, then ask the reviewer the returned question.
5. When the operator explicitly states a durable fact, the runtime may call `brain.record(..., instruction={"authorized": True, "explicit": True, "fact": <exact operator text>})`. The model cannot supply that instruction.
6. Conversational yes/no must bind to the delivered proposal id and exact lesson. Reuse the existing approval owner. Pass the real actor. Do not add a second yes parser in learning.
7. Voice turns currently omit `update_brain`. Keep lesson proposal on text until voice approval is designed.
8. Verified outcomes stay disabled until a trusted producer can name company, subject and event.

## Do not change here

- `app/conversation.py`, `app/dispatcher.py`, delegation, quoted-request parsing, or PR #30 team routing.
- Existing `app/runner.py` profile loading already calls `learning.prompt_for`. Keep that hook when merging #30's `_shared_context` edits.
- Do not introduce a second approval system.

## Overlap with #30

#30 edits `app/runner.py`, `scripts/check.py`, `templates/agent/agent.yaml`, `AGENTS.md` and `guides/HOW_TO_ADD_AN_AGENT.md`. This branch also touches those files for agent creation and the learning profile. Merge the learning profile hook after #30's `_shared_context` and template comments, and keep `test_learning` registered beside `test_team_core`.
