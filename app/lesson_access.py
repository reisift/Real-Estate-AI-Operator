"""Who may still see lesson text that was put into a conversation.

A turn that shows lesson text carries a list of bindings under FIELD. Delivery, history, saved
context, handoffs and resumed work all ask `lost`. Each part is checked on its own.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_TAKEN_FOR: ContextVar[str | None] = ContextVar("lesson_company", default=None)

FIELD = "lesson_access"
COMPANY = "learning_company"
WITHHELD = "Your access to that lesson changed, so I left this answer out."
_PARTS = ("user", "reviewer", "agent", "agent_id", "company", "account", "connection")


def company() -> str:
    from . import learning

    try:
        return learning.company_id()
    except learning.CompanyError:
        return ""


def same_company(payload: dict) -> bool:
    """True only when this work was taken in for the company configured now."""
    now = company()
    return bool(now) and (payload or {}).get(COMPANY) == now


@contextmanager
def reading(payload: dict):
    """Work taken in for one company reads only that company's learned knowledge."""
    token = _TAKEN_FOR.set(str(payload.get(COMPANY) or "") if COMPANY in payload else None)
    try:
        yield
    finally:
        _TAKEN_FOR.reset(token)


def readable() -> bool:
    taken = _TAKEN_FOR.get()
    return taken is None or bool(taken) and taken == company()


def bind(agent, payload: dict, reviewer: str) -> dict:
    """`reviewer` is empty when the sender wrote the proposal without authority to review it."""
    from . import learning, origin

    return {"user": str(payload.get("operator_id") or ""), "reviewer": reviewer, "agent": agent.name,
            "agent_id": learning.agent_id(agent), "company": payload.get(COMPANY) or "",
            "account": origin.account(payload) or "", "connection": origin.connection() or ""}


def holds(binding, payload: dict) -> bool:
    from . import learning, origin, registry

    if not isinstance(binding, dict) or any(part not in binding for part in _PARTS):
        return False
    payload = payload or {}
    user = str(payload.get("operator_id") or "")
    if not user or binding["user"] != user:
        return False
    if not binding["company"] or binding["company"] != company():
        return False
    if binding["connection"] != (origin.connection() or "") or binding["account"] != (origin.account(payload) or ""):
        return False
    agent = registry.roster().get(binding["agent"])
    if agent is None or not learning.identity_ready(agent) or learning.agent_id(agent) != binding["agent_id"]:
        return False
    return not binding["reviewer"] or learning.chat_reviewer(agent, user) == binding["reviewer"]


def of(payload: dict | None) -> list:
    held = (payload or {}).get(FIELD)
    if not held:
        return []
    return list(held) if isinstance(held, list) else [held]


def lost(payload: dict | None, reader: dict | None = None) -> bool:
    """Whether any lesson text this work holds may no longer be shown to `reader`."""
    return any(not holds(b, payload if reader is None else reader) for b in of(payload))


def merge(into: list, *sources) -> list:
    for source in sources:
        for binding in of(source):
            if binding not in into:
                into.append(binding)
    return into


def keep(payload: dict, *sources) -> dict:
    """Add the bindings of `sources` to `payload`. Nothing here removes one."""
    held = merge(of(payload), *sources)
    if held:
        payload[FIELD] = held
    return payload
