"""Reviewed learning: company knowledge, agent goals, proposals, outcomes.

Five stores stay separate:

1. Approved shared company knowledge lives in `brain/` plus reviewed company lessons.
2. Individual agent knowledge lives under `agents/<folder>/brain/` and is keyed by stable id.
3. Proposed lessons wait in a company-scoped inbox until a human decides.
4. Verified outcomes keep evidence. A summary alone cannot prove a strategy.
5. Temporary conversation context stays in the chat turn. This module never stores it.

A proposal does not change approved knowledge. A refusal writes no lesson. An approval
applies only the exact stored lesson. Learning never grants permissions, spending or
business-rule changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import bus, config, lesson_access, privacy, state
from .registry import Agent

COMPANY_ENV = "COMPANY_ID"
DEFAULT_COMPANY = "local"
MAX_TEXT = 400
MAX_WHY = 400
MAX_EVIDENCE = 800
AUDIENCES = ("agent", "company")
# No trusted outcome producer is wired in this pass.
TRUSTED_OUTCOME_SOURCES: frozenset[str] = frozenset()

_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_COMPANY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_ADDRESS = re.compile(
    r"\b\d{1,6}\s+[A-Za-z0-9.'-]+(?:\s+[A-Za-z0-9.'-]+){0,4}\s+"
    r"(?:st|street|ave|avenue|rd|road|dr|drive|ln|lane|way|blvd|ct|court)\b",
    re.I,
)
_PHONE = re.compile(
    r"(?<!\w)(?:\+?1[ .-]?)?(?:\(\d{3}\) ?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\w)"
    r"|(?<![\w+])\+?1?[2-9]\d{2}[2-9]\d{6}(?!\w)"
)
_GUESS = re.compile(
    r"\b(i think|i guess|probably|maybe|might be|seems like|unsupported|placeholder)\b",
    re.I,
)
_AUTHORITY = re.compile(
    r"\b("
    r"grant(?:s|ed|ing)? (?:me |us |this agent )?(?:write|writes|spend|permission|access)|"
    r"authorize spend|raise (?:the )?(?:spend|limit|budget)|"
    r"enable writes|paid opens?|"
    r"contact (?:the )?seller|text (?:the )?seller|call (?:the )?seller|"
    r"change (?:the )?(?:playbook|business rule|assignment)|"
    r"turn on (?:the )?sequence"
    r")\b",
    re.I,
)
_WEAK_EVIDENCE = frozenset({"guess", "i think", "probably", "maybe", "n/a", "none", "unknown", "todo"})


class CompanyError(ValueError):
    """An explicit company id is missing or not usable. Fail closed."""


def unconfigured_local() -> bool:
    """True only when COMPANY_ID is absent. Explicit blank, local or invalid ids are not local fallback."""
    return COMPANY_ENV not in os.environ


def _usable_company(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    if not cleaned or cleaned == DEFAULT_COMPANY or not _COMPANY.fullmatch(cleaned):
        raise CompanyError("invalid company id")
    return cleaned


def company_id(explicit: str | None = None) -> str:
    """Resolve the company. Unconfigured local use may fall back. Invalid explicit ids fail closed."""
    if explicit is not None:
        cleaned = explicit.strip().lower()
        if cleaned == DEFAULT_COMPANY and unconfigured_local():
            return DEFAULT_COMPANY
        return _usable_company(explicit)
    if unconfigured_local():
        return DEFAULT_COMPANY
    return _usable_company(str(os.environ.get(COMPANY_ENV) or ""))


def learned_key(company: str | None = None) -> str:
    return f"brain:learned:{company_id(company)}"


def learned_file(company: str | None = None) -> str:
    cid = company_id(company)
    return "learned.md" if cid == DEFAULT_COMPANY else f"learned.{cid}.md"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _key(kind: str, company: str | None = None) -> str:
    return f"learn:{company_id(company)}:{kind}"


def _load(kind: str, company: str | None = None) -> Any:
    return state.get(_key(kind, company))


def _exact(value: str) -> str:
    return " ".join((value or "").split())


def _text(value: str, limit: int) -> str:
    return _exact(value)[:limit]


def _bounded(value: str, limit: int) -> str | None:
    text = _exact(value)
    if len(text) > limit:
        return None
    return text


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        raw = json.loads(raw)
    return dict(raw) if isinstance(raw, dict) else {}


def _as_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        raw = json.loads(raw)
    return [row for row in raw if isinstance(row, dict)] if isinstance(raw, list) else []


def fingerprint(proposal: dict[str, Any]) -> str:
    payload = {
        "agent_id": proposal.get("agent_id") or "",
        "audience": proposal.get("audience") or "",
        "evidence": proposal.get("evidence") or "",
        "lesson": proposal.get("lesson") or "",
        "why": proposal.get("why") or "",
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def blocked_reason(*parts: str, require_evidence: bool = False, evidence: str = "") -> str:
    """Why this text cannot become company or agent knowledge. Empty means it may proceed."""
    blob = " ".join(part for part in parts if part)
    if privacy.has_contact(blob) or _PHONE.search(blob):
        return "Keep phone numbers, email addresses and seller contact details out of lessons."
    if _ADDRESS.search(blob):
        return "Keep individual property details on the record, not in a lesson."
    if _AUTHORITY.search(blob):
        return "A lesson cannot grant permissions, authorize spending or change business rules."
    if require_evidence:
        cleaned = _exact(evidence)
        if len(cleaned) < 12 or cleaned.casefold() in _WEAK_EVIDENCE or _GUESS.search(cleaned):
            return "A lesson needs supporting evidence. A guess is not enough."
        if _GUESS.search(blob) and not re.search(r"\b(\d+|record|outcome|operator said|verified)\b", cleaned, re.I):
            return "Do not promote a guess or unsupported conclusion into knowledge."
    elif _GUESS.search(blob):
        return "Do not promote a guess or unsupported conclusion into knowledge."
    return ""


def _identity(root: Path | None) -> dict[str, str] | None:
    """The configured identity. None when there is no file, {} when the file can't be trusted."""
    if not root:
        return None
    path = root / "brain" / "identity.yaml"
    if not (path.exists() or path.is_symlink()):
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    stored, reviewer = data.get("id"), data.get("reviewer")
    if not isinstance(stored, str) or not isinstance(reviewer, str):
        return {}
    stored, reviewer = stored.strip().lower(), reviewer.strip()
    return {"id": stored, "reviewer": reviewer} if _ID.fullmatch(stored) and reviewer else {}


def agent_id(agent: Agent | None = None, *, folder: Path | None = None, name: str = "") -> str:
    """Stable id from identity.yaml, else the current folder/name. Existing teams need no migration.
    A broken or incomplete identity file has no id."""
    root = folder or (agent.cwd if agent else None)
    fallback = (agent.name if agent else name) or (root.name if root else "")
    found = _identity(root)
    return fallback if found is None else found.get("id", "")


def _agent_roots() -> list[Path]:
    roots = []
    configured = Path(config.AGENTS_DIR)
    roots.append(configured if configured.is_absolute() else config.REPO_ROOT / configured)
    return roots


def identity_conflict(folder: Path, stable_id: str) -> bool:
    """True when another employee folder already claims this stable id."""
    seen = {folder.resolve()} if folder.exists() else {folder}
    bases = [folder.parent, *_agent_roots()]
    for base in bases:
        if not base.is_dir():
            continue
        for other in base.iterdir():
            resolved = other.resolve()
            if resolved in seen or not other.is_dir():
                continue
            seen.add(resolved)
            if agent_id(folder=other, name=other.name) == stable_id:
                return True
    return False


def _lost_identity(folder: Path, stable_id: str, company: str | None = None) -> bool:
    """The identity file is gone, but lessons were recorded under it. That is not a legacy employee."""
    if _identity(folder) is not None:
        return False
    try:
        rows = [*_inbox(company).values(), *_approved(company)]
    except CompanyError:
        return False
    return any(r.get("configured") and r.get("agent_id") == stable_id for r in rows)


def identity_ready(agent: Agent) -> bool:
    """False when this employee has no unique, trustworthy stable id. Private knowledge stays closed."""
    stable = agent_id(agent)
    return bool(stable) and not identity_conflict(agent.cwd, stable) and not _lost_identity(agent.cwd, stable)


def reviewer_for(agent: Agent | None = None, *, folder: Path | None = None) -> str:
    root = folder or (agent.cwd if agent else None)
    if root:
        found = _identity(root)
        if found is not None:
            return found.get("reviewer", "")
        path = root / "brain" / "learning.md"
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            match = re.search(r"(?im)^\s*[-*]*\s*\**Reviewer\**\s*[—:-]\s*(.+)$", text)
            if match:
                return match.group(1).strip()
    return "Operator"


def goal_version(agent: Agent | None = None, *, folder: Path | None = None) -> str:
    root = folder or (agent.cwd if agent else None)
    if not root:
        return ""
    path = root / "brain" / "learning.md"
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def ensure_identity(folder: Path, stable_id: str, reviewer: str = "Operator") -> Path:
    """Create identity.yaml only when missing. Never overwrite a personalized file."""
    brain = folder / "brain"
    brain.mkdir(parents=True, exist_ok=True)
    path = brain / "identity.yaml"
    if path.exists():
        return path
    wanted = (stable_id or "").strip().lower()
    if not _ID.fullmatch(wanted):
        raise ValueError("invalid agent identity")
    if identity_conflict(folder, wanted):
        raise ValueError("duplicate agent identity")
    payload = {"id": wanted, "reviewer": reviewer or "Operator"}
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def _inbox(company: str | None = None) -> dict[str, dict[str, Any]]:
    return _as_dict(_load("inbox", company))


def _approved(company: str | None = None) -> list[dict[str, Any]]:
    return _as_list(_load("approved", company))


def _outcomes(company: str | None = None) -> list[dict[str, Any]]:
    return _as_list(_load("outcomes", company))


def _claims(company: str | None = None) -> list[dict[str, Any]]:
    return _as_list(_load("claims", company))


def record_claim(
    *,
    agent_id: str,
    kind: str,
    subject: str,
    evidence: str,
    company: str | None = None,
) -> dict[str, Any]:
    """Keep an unverified observation separate from verified outcomes."""
    kind, subject, evidence = _bounded(kind, 80), _bounded(subject, 120), _bounded(evidence, MAX_EVIDENCE)
    if not kind or not subject or not evidence or len(evidence) < 8:
        return {"ok": False, "error": "A claim needs a kind, a subject reference and evidence."}
    row = {
        "id": uuid.uuid4().hex[:12],
        "company": company_id(company),
        "agent_id": agent_id,
        "kind": kind,
        "subject": subject,
        "evidence": privacy.mask_text(evidence),
        "verified": False,
        "at": _now(),
    }

    def insert(old: Any) -> tuple[Any, Any]:
        rows = _as_list(old)
        rows.append(row)
        return rows[-200:], row

    state.update(_key("claims", company), insert)
    return {"ok": True, "claim": row, "verified": False}


def record_outcome(
    *,
    agent_id: str,
    kind: str,
    subject: str,
    evidence: str,
    verified: bool = False,
    source: str = "",
    company: str | None = None,
    event_id: str = "",
) -> dict[str, Any]:
    """Store a verified outcome only from a trusted producer tied to company, subject and event."""
    source = (source or "").strip()
    if not verified or source not in TRUSTED_OUTCOME_SOURCES or not (event_id or "").strip():
        return {
            "ok": False,
            "error": "Verified outcome collection is disabled until a trusted producer is wired.",
        }
    kind, subject, evidence = _bounded(kind, 80), _bounded(subject, 120), _bounded(evidence, MAX_EVIDENCE)
    if not kind or not subject or not evidence or len(evidence) < 8:
        return {"ok": False, "error": "An outcome needs a kind, a subject reference and evidence."}
    if reason := blocked_reason(kind, evidence):
        if "phone" in reason or "permissions" in reason or "property" in reason:
            return {"ok": False, "error": reason}
    row = {
        "id": uuid.uuid4().hex[:12],
        "company": company_id(company),
        "agent_id": agent_id,
        "kind": kind,
        "subject": subject,
        "event_id": event_id.strip(),
        "source": source,
        "evidence": privacy.mask_text(evidence),
        "verified": True,
        "at": _now(),
    }

    def insert(old: Any) -> tuple[Any, Any]:
        rows = _as_list(old)
        rows.append(row)
        return rows[-200:], row

    state.update(_key("outcomes", company), insert)
    return {"ok": True, "outcome": row}


def propose(
    agent: Agent,
    *,
    lesson: str,
    why: str,
    evidence: str,
    audience: str = "agent",
    reviewer: str = "",
    outcome_ids: list[str] | None = None,
    company: str | None = None,
    source: str = "",
) -> dict[str, Any]:
    """Queue one exact lesson for review. Approved knowledge stays unchanged."""
    lesson, why, evidence = _bounded(lesson, MAX_TEXT), _bounded(why, MAX_WHY), _bounded(evidence, MAX_EVIDENCE)
    audience = (audience or "agent").strip().lower()
    if audience not in AUDIENCES:
        return {"ok": False, "error": "audience must be agent or company"}
    if lesson is None or why is None or evidence is None:
        return {"ok": False, "error": "Ask for a shorter lesson, reason or evidence. Text is never truncated."}
    if len(lesson) < 8 or len(why) < 8:
        return {"ok": False, "error": "A proposal needs the lesson and why it matters."}
    if reason := blocked_reason(lesson, why, evidence, require_evidence=True, evidence=evidence):
        return {"ok": False, "error": reason}

    if not identity_ready(agent):
        return {"ok": False, "error": "This employee's identity is missing, invalid or duplicated. Lessons stay closed until it is fixed."}
    stable = agent_id(agent)

    cited = []
    known = {row["id"]: row for row in _outcomes(company)}
    for oid in outcome_ids or []:
        row = known.get(str(oid))
        if not row or not row.get("verified") or row.get("company") != company_id(company):
            return {"ok": False, "error": "Cite only verified outcomes from this company."}
        cited.append(row["id"])

    designated = reviewer_for(agent)
    if not designated:
        return {"ok": False, "error": "This employee has no designated reviewer."}
    proposal = {
        "id": uuid.uuid4().hex[:12],
        "company": company_id(company),
        "agent_id": stable,
        "agent_name": agent.name,
        "agent_cwd": str(agent.cwd),
        "lesson": lesson,
        "why": why,
        "evidence": evidence,
        "audience": audience,
        "reviewer": designated,
        "goal_version": goal_version(agent),
        "outcome_ids": cited,
        "status": "pending",
        "created_at": _now(),
    }
    # A model-supplied reviewer name is ignored. The identity file owns the reviewer.
    proposal["fingerprint"] = fingerprint(proposal)
    if _identity(agent.cwd):
        proposal["configured"] = True
    if source:
        proposal["source"] = source  # The connection whose evidence it was drawn from.

    def insert(old: Any) -> tuple[Any, Any]:
        inbox = _as_dict(old)
        inbox[proposal["id"]] = proposal
        return inbox, proposal

    state.update(_key("inbox", company), insert)
    question = (
        f"Should I remember this exact lesson for "
        f"{'the company' if audience == 'company' else agent.label}? "
        f"{lesson} Why it matters: {why}"
    )
    return {
        "ok": True,
        "saved": False,
        "proposal": proposal,
        "question": question,
        "note": "Nothing is remembered until the reviewer approves this exact lesson.",
    }


def _same_reviewer(given: str, designated: str) -> bool:
    return bool(given and designated and given.strip().casefold() == designated.strip().casefold())


def current_reviewer(proposal: dict[str, Any]) -> str:
    """Designated reviewer from the employee's current identity file. Empty if it cannot be established."""
    folder = Path(str(proposal.get("agent_cwd") or ""))
    if not folder.is_dir():
        return ""
    return reviewer_for(folder=folder)


def proposal_identity_matches(proposal: dict[str, Any]) -> bool:
    """True only when the folder still belongs to the employee who made the proposal."""
    folder = Path(str(proposal.get("agent_cwd") or ""))
    wanted = str(proposal.get("agent_id") or "").strip().lower()
    if not wanted or not folder.is_dir():
        return False
    if proposal.get("configured") and _identity(folder) is None:
        return False
    return agent_id(folder=folder, name=folder.name) == wanted


def _denied(error: str) -> dict[str, Any]:
    return {"ok": False, "saved": False, "error": error}


def decide(
    proposal_id: str,
    decision: str,
    *,
    reviewer: str,
    lesson: str | None = None,
    company: str | None = None,
    actor: str | None = None,
    sender: str = "",
    expected: str = "",
) -> dict[str, Any]:
    """Approve or refuse one proposal. Approval copies only the stored lesson text."""
    decision = (decision or "").strip().lower()
    if decision not in {"approve", "refuse"}:
        return _denied("decision must be approve or refuse")
    if actor is not None and not _same_reviewer(actor, reviewer):
        return _denied("The actor does not match the designated reviewer.")

    cid = company_id(company)
    inbox_key, approved_key = _key("inbox", cid), _key("approved", cid)

    with bus.transaction(f"learn:{cid}") as tx:
        inbox = _as_dict(tx.get(inbox_key, lock=True))
        approved = _as_list(tx.get(approved_key, lock=True))
        proposal = inbox.get(str(proposal_id))
        if not proposal:
            return _denied("No proposal with that id in this company.")
        folder = Path(str(proposal.get("agent_cwd") or ""))
        if folder and identity_conflict(folder, str(proposal.get("agent_id") or "")):
            return _denied("This employee's identity is missing, invalid or duplicated. Lessons stay closed until it is fixed.")
        if not proposal_identity_matches(proposal):
            return _denied("This proposal belongs to a different employee identity.")
        designated = current_reviewer(proposal)
        if not _same_reviewer(reviewer, designated):
            return _denied("Only the designated reviewer can decide this lesson.")
        if actor is not None and not _same_reviewer(actor, designated):
            return _denied("Only the designated reviewer can decide this lesson.")
        if proposal.get("status") != "pending":
            return _denied("That proposal is already decided.")
        if expected and (proposal.get("fingerprint") != expected or fingerprint(proposal) != expected):
            return _denied("This proposal changed after it was shown.")
        if lesson is not None:
            supplied = _exact(lesson)
            if supplied != proposal.get("lesson"):
                return _denied("Approval applies only to the exact proposed lesson.")

        decided = {
            **proposal,
            "status": "approved" if decision == "approve" else "refused",
            "decided_at": _now(),
            "decided_by": reviewer.strip(),
            **({"decided_sender": sender} if sender else {}),
        }
        inbox[proposal["id"]] = decided
        tx.put(inbox_key, inbox)

        if decision == "refuse":
            return {
                "ok": True,
                "saved": False,
                "proposal": decided,
                "note": "Refusal saved no lesson.",
            }

        if not any(row.get("fingerprint") == proposal["fingerprint"] for row in approved):
            approved.append({
                "id": proposal["id"],
                "company": proposal["company"],
                "agent_id": proposal["agent_id"],
                "lesson": proposal["lesson"],
                "why": proposal["why"],
                "evidence": proposal["evidence"],
                "audience": proposal["audience"],
                "reviewer": decided["decided_by"],
                "goal_version": proposal.get("goal_version") or "",
                "fingerprint": proposal["fingerprint"],
                "at": decided["decided_at"],
                **({"configured": True} if proposal.get("configured") else {}),
            })
            tx.put(approved_key, approved[-200:])
        return {
            "ok": True,
            "saved": True,
            "proposal": decided,
            "lesson": proposal["lesson"],
            "note": "Remembered only this exact lesson. Permissions, spending and business rules are unchanged.",
        }


def pending(company: str | None = None, agent: Agent | None = None) -> list[dict[str, Any]]:
    rows = [row for row in _inbox(company).values() if row.get("status") == "pending"]
    if agent is None:
        return rows
    if not identity_ready(agent):
        return []
    stable = agent_id(agent)
    return [row for row in rows if row.get("agent_id") == stable]


def pending_for_reviewer(actor: str, company: str | None = None) -> list[dict[str, Any]]:
    """Pending lessons this reviewer may see. Missing or unrelated actors get nothing."""
    if not (actor or "").strip():
        return []
    visible = []
    for row in pending(company):
        folder = Path(str(row.get("agent_cwd") or ""))
        if folder and identity_conflict(folder, str(row.get("agent_id") or "")):
            continue
        if not proposal_identity_matches(row):
            continue
        if _same_reviewer(actor, current_reviewer(row)):
            visible.append(row)
    return visible


def approved_for(agent: Agent | None = None, *, company: str | None = None) -> list[dict[str, Any]]:
    if not lesson_access.readable():
        return []
    rows = _approved(company)
    if agent is None:
        return [row for row in rows if row.get("audience") == "company"]
    company_rows = [row for row in rows if row.get("audience") == "company"]
    if not identity_ready(agent):
        return company_rows
    stable = agent_id(agent)
    return [
        row for row in rows
        if row.get("audience") == "company" or (row.get("audience") == "agent" and row.get("agent_id") == stable)
    ]


def render_company(company: str | None = None) -> str:
    rows = approved_for(company=company)
    if not rows:
        return ""
    lines = ["## Approved lessons (reviewed)", ""]
    for row in rows[-40:]:
        lines.append(f"- {row.get('lesson')} _(reviewer: {row.get('reviewer')})_")
    return "\n".join(lines)


def prompt_for(agent: Agent) -> str:
    """Agent-local profile for the prompt. Empty when this employee has not opted in."""
    try:
        company_id()
    except CompanyError:
        return ""
    if not identity_ready(agent):
        return ""
    learning = ""
    path = agent.cwd / "brain" / "learning.md"
    if path.is_file():
        try:
            learning = path.read_text(encoding="utf-8").strip()
        except OSError:
            learning = ""
    notes = [
        row for row in (_approved() if lesson_access.readable() else [])
        if row.get("audience") == "agent" and row.get("agent_id") == agent_id(agent)
    ]
    if not learning and not notes:
        return ""
    body = [f"# Your agent profile\nRole: {agent.role}\nJob: {agent.job_for_operator}"]
    if learning:
        body.append(learning)
    if notes:
        lines = ["## Reviewed notes for this employee", ""]
        lines.extend(f"- {row.get('lesson')}" for row in notes[-20:])
        body.append("\n".join(lines))
    return "\n\n".join(body)


def tools(agent: Agent, actor: str | None = None):
    """Chat tools for proposing a lesson. Wire these in the runner; do not apply them here.

    Listing is limited to this agent's proposals. These tools cannot approve or refuse.
    """
    from .skills import Tool

    def propose_lesson(args: dict) -> dict:
        ids = args.get("outcome_ids") or []
        if isinstance(ids, str):
            ids = [part.strip() for part in ids.split(",") if part.strip()]
        return propose(
            agent,
            lesson=str(args.get("lesson") or ""),
            why=str(args.get("why") or ""),
            evidence=str(args.get("evidence") or ""),
            audience=str(args.get("audience") or "agent"),
            outcome_ids=list(ids),
        )

    def list_pending(args: dict) -> dict:
        if not identity_ready(agent):
            return {"ok": False, "proposals": [], "error": "This employee's identity is missing, invalid or duplicated. Lessons stay closed until it is fixed."}
        who = os.environ.get("LEARNING_ACTOR", "").strip() if actor is None else actor.strip()
        if not _same_reviewer(who, reviewer_for(agent)):
            return {"ok": False, "proposals": [], "error": "Only the designated reviewer can list pending lessons."}
        rows = pending(agent=agent)
        return {"ok": True, "proposals": rows, "note": "Pending lessons are not company knowledge."}

    return [
        Tool(
            name="propose_lesson",
            skill="",
            schema={
                "name": "propose_lesson",
                "description": (
                    "Propose one durable lesson for human review. Explain why it matters and cite evidence. "
                    "This does not save company knowledge. Ask the reviewer whether to remember the exact lesson. "
                    "Do not include seller details, guesses, permissions, spending or business-rule changes."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "lesson": {"type": "string", "description": "The exact lesson to remember if approved."},
                        "why": {"type": "string", "description": "Why this matters for the operator."},
                        "evidence": {"type": "string", "description": "Verified evidence, counts, dates or operator words."},
                        "audience": {"type": "string", "enum": list(AUDIENCES)},
                        "outcome_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional verified outcome ids from this company.",
                        },
                    },
                    "required": ["lesson", "why", "evidence"],
                },
            },
            run=propose_lesson,
        ),
        Tool(
            name="list_lesson_proposals",
            skill="",
            schema={
                "name": "list_lesson_proposals",
                "description": "List this employee's pending lesson proposals. Pending text is not approved knowledge.",
                "input_schema": {"type": "object", "properties": {}},
            },
            run=list_pending,
        ),
    ]


REVIEWERS_ENV = "LEARNING_REVIEWERS"
COMPANY_REVIEWER = "Operator"


def chat_roles(sender: str) -> list[str]:
    """Reviewer names the deployment gave this authenticated chat user. `LEARNING_REVIEWERS` holds
    `<user id>=<reviewer>` pairs separated by semicolons. Unset or malformed authorizes nobody.
    LEARNING_ACTOR belongs to the local command and is never read here."""
    sender = str(sender or "").strip()
    pairs = [part.strip() for part in os.environ.get(REVIEWERS_ENV, "").split(";") if part.strip()]
    roles: list[str] = []
    for pair in pairs:
        user, sep, role = (piece.strip() for piece in pair.partition("="))
        if not sep or not user or not role:
            return []
        if sender and user == sender:
            roles.append(role)
    return roles


def chat_reviewer(agent: Agent, sender: str) -> str:
    """This employee's designated reviewer when the sender holds that role, else ""."""
    if not chat_roles(sender) or not identity_ready(agent):
        return ""
    designated = reviewer_for(agent)
    return designated if any(_same_reviewer(role, designated) for role in chat_roles(sender)) else ""


def chat_operator(agent: Agent, sender: str) -> bool:
    """Whether this sender may save a company fact directly: the company operator or this employee's reviewer."""
    if not chat_roles(sender) or not identity_ready(agent):
        return False
    return bool(chat_reviewer(agent, sender)) or any(_same_reviewer(r, COMPANY_REVIEWER) for r in chat_roles(sender))


def proposal(proposal_id: str, company: str | None = None) -> dict[str, Any]:
    return dict(_inbox(company).get(str(proposal_id)) or {})


def template_has_customer_knowledge(template_dir: Path | None = None) -> list[str]:
    """Return template files that look like they carry a customer's lessons or records."""
    root = template_dir or (config.REPO_ROOT / "templates" / "agent")
    problems = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if _PHONE.search(text) or "brain:learned" in text or "learn:" in text:
            problems.append(path.relative_to(root).as_posix())
    return problems


def trusted_operator_fact(instruction: Any, fact: str) -> bool:
    """True only when the runtime independently established an authorized exact instruction."""
    if not isinstance(instruction, dict):
        return False
    if instruction.get("authorized") is not True or instruction.get("explicit") is not True:
        return False
    supplied, wanted = _exact(str(instruction.get("fact") or "")), _exact(fact)
    if not supplied or len(supplied) > MAX_TEXT or len(wanted) > MAX_TEXT:
        return False
    return supplied == wanted


def cli_storage_problem() -> str:
    """Empty when the CLI can see durable shared storage. Memory queues stay in the running process."""
    if bus._use_memory():
        return (
            "This review command cannot see an in-memory queue. Memory mode keeps proposals in the "
            "running process only. Use durable DATABASE_URL storage, or review inside that process. "
            "A restart clears an in-memory queue."
        )
    return ""
