"""Which sibling skills a parent skill may run for the current agent, and what each may spend.

A playbook skill (market-analysis, underwrite) runs other skills as steps. A step is an action of
its own: it runs only if this agent holds that skill, installed, routed and enabled, and it opens
no more paid detail than that skill's own assignment allows. The runtime opens the gate for every
tool call (app/skills.py); a parent checks `blocked()` before it uses or imports a child.

Some shared calculations in clients/ make another skill's paid pull (SHARED_PULLS). They enter
that skill with `step()`, so its limit holds there too. The rest are plain libraries.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import yaml
from datasift_account import _DETAIL_REMAINING, CRMError, DetailAllowance

# Skills whose shared client code makes another skill's paid pull. That skill's settings count
# toward this skill's version (app/fingerprint.py). scripts/test_limits.py finds a missing one.
SHARED_PULLS = {
    "demand-score": ("unique-buyers",),
    "farm-rank": ("unique-buyers",),
    "underwrite": ("siftmap-buyer-finder",),
}


class _Gate:
    """One tool call: the skills it may run, their paid limits, and what each has opened so far."""

    def __init__(self, skills, limits: dict[str, int] | None) -> None:
        self.skills = frozenset(skills)
        self.limits = dict(limits or {})
        self.opened: dict[str, list[DetailAllowance]] = {}

    def allowance(self, skill: str, parent: DetailAllowance | None) -> DetailAllowance:
        """What this skill has left in this call, under everything the parent has left."""
        earlier = self.opened.setdefault(skill, [])
        node = DetailAllowance(self.limits[skill] - sum(n.used for n in earlier), parent)
        node.step = skill
        earlier.append(node)
        return node


class StepOff(CRMError):
    """A shared pull belongs to a skill this agent has switched off. Nothing was opened."""


_GATE: ContextVar[_Gate | None] = ContextVar("skill_gate", default=None)


@contextmanager
def allowed(skills, limits: dict[str, int] | None = None):
    """The skills this agent may run as steps during this call, and each one's paid ceiling.

    `limits` names every skill the agent has installed; one that's switched off is 0."""
    gate_token = _GATE.set(_Gate(skills, limits))
    budget_token = _DETAIL_REMAINING.set(_DETAIL_REMAINING.get())
    try:
        yield
    finally:
        _DETAIL_REMAINING.reset(budget_token)
        _GATE.reset(gate_token)


def _routed(skill_dir: Path) -> bool:
    runbook = skill_dir / "SKILL.md"
    try:
        text = runbook.read_text(encoding="utf-8")
    except OSError:
        return False
    if not text.startswith("---"):
        return False
    try:
        front = yaml.safe_load(text.split("---", 2)[1]) or {}
    except yaml.YAMLError:
        return False
    return bool(((front.get("model") or {}) if isinstance(front, dict) else {}).get("primary"))


def blocked(skill: str, skills_root: Path) -> str:
    """Empty when the step may run; otherwise the reason it may not.

    A step that may run also becomes the current one: until the parent's next check, paid opens
    count against this skill's own limit. Its limit covers every time it runs in the same call."""
    folder = skills_root / skill
    if not (folder / "scripts").is_dir():
        return f"the {skill} skill is not installed for this agent"
    gate = _GATE.get()
    if gate is None:
        # Local command-line runs have no runtime gate: only a routed (A/B-tested) skill runs.
        return "" if _routed(folder) else f"the {skill} skill is switched off (no model.primary in its SKILL.md)"
    if skill not in gate.skills:
        return f"the {skill} skill is switched off or not assigned to this agent"
    if skill in gate.limits:
        here = _DETAIL_REMAINING.get()
        # The next step replaces the last one; a budget the parent opened stays above both.
        if here is not None and here.step:
            here = here.parent
        _DETAIL_REMAINING.set(gate.allowance(skill, here))
    return ""


def usable(skill: str) -> bool:
    """False when this agent has the skill but it's switched off, so a saved result isn't used either."""
    gate = _GATE.get()
    return gate is None or skill in gate.skills or skill not in gate.limits


@contextmanager
def step(skill: str):
    """Shared client code making `skill`'s paid pull: held to that skill's limit as well as the
    caller's. An agent that doesn't have the skill at all is held to the caller's limit alone."""
    gate = _GATE.get()
    if not usable(skill):
        raise StepOff(f"the {skill} skill is switched off for this agent")
    here = _DETAIL_REMAINING.get()
    if gate is None or skill not in gate.limits or (
            here is not None and any(n.step == skill for n in here.chain())):
        yield
        return
    token = _DETAIL_REMAINING.set(gate.allowance(skill, here))
    try:
        yield
    finally:
        _DETAIL_REMAINING.reset(token)


def paid_room(cap: int) -> int:
    """`cap`, lowered to what the current call may still open. The tool's own maximum still holds."""
    here = _DETAIL_REMAINING.get()
    return max(0, int(cap) if here is None else min(int(cap), here.left()))
