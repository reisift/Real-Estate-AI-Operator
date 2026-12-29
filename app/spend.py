"""Spend ledger. Ask in chat how much an agent or a model has cost.

Same idea as Candy Shop storing usage on the finished task: each model call is kept, and a
spend question is answered from those numbers instead of by another model call.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import bus, chat, llm
from .channels import Room, named_members
from .registry import load_agents

ET = ZoneInfo("America/New_York")

_ASK = ("how much", "what have", "what's our", "whats our", "what did we", "what'd we")
_SPENT = {"spent", "spend", "spending"}
_COST = {"cost", "costs", "costing"}
_FILLER = frozenset(
    "how much have has i we you they spent spend spending cost costs costing on in for the this "
    "week month today all time so far total please hey hi yo ok okay whats what's what did do does "
    "of my our a an any each per by from to and or it that these those me us just show tell give "
    "about with across last past llm llms model models agent agents ever recorded".split()
)
# Spoken skill → the folder stored on a model call.
_SKILL_ALIASES = {
    "comp": "comps",
    "comps": "comps",
    "comping": "comps",
    "arv": "comps",
    "rehab": "rehab",
    "kpi": "kpi",
    "doors": "doors",
    "lookup": "lookup",
}
_SKILL_FOLDERS = {
    "comps": {"real-estate-comping", "comps"},
    "rehab": {"rehab-estimator", "rehab"},
    "kpi": {"lead-management-kpi-qa", "kpi-engine", "kpi"},
    "doors": {"doors-to-deal", "doors"},
    "lookup": {"datasift-record-lookup", "lookup"},
}
_SKILL_LABEL = {
    "comps": "comps",
    "rehab": "rehab",
    "kpi": "KPI",
    "doors": "doors to deal",
    "lookup": "record lookup",
}
_SELF = {"i", "me", "my", "you", "your"}
_TEAM = {"our", "we", "team", "everyone"}
_LAST = {"that", "last", "latest", "just"}

# A family name matches the model id. "anthropic" and "openrouter" are the provider prefix.
_MODEL_ALIASES = {
    "claude": "claude",
    "sonnet": "sonnet",
    "opus": "opus",
    "haiku": "haiku",
    "gpt": "gpt",
    "gemini": "gemini",
    "muse": "muse",
    "anthropic": "anthropic:",
    "openrouter": "openrouter:",
}


def billable(calls: list[dict] | None) -> list[dict]:
    """The fields the ledger keeps from one task's model calls."""
    kept: list[dict] = []
    for call in calls or []:
        if not isinstance(call, dict):
            continue
        row = {
            "model": str(call.get("model") or ""),
            "input_tokens": int(call.get("input_tokens") or 0),
            "output_tokens": int(call.get("output_tokens") or 0),
            "cost_usd": float(call.get("cost_usd") or 0),
        }
        if call.get("agent"):
            row["agent"] = str(call["agent"])
        if call.get("skill"):
            row["skill"] = str(call["skill"])
        if call.get("failed"):
            row["failed"] = True  # Count its charge without attributing the answer to it.
        kept.append(row)
    return kept


def attempts(outcome: llm.LLMResponse | llm.LLMError, agent: str, skill: str = "") -> list[dict]:
    """A failed chain already includes the last attempt. Only a success adds a reply."""
    calls = [{**call, "failed": True} for call in outcome.failed]
    if not isinstance(outcome, llm.LLMError):
        calls.append(outcome.usage())
    for call in calls:
        call["agent"] = agent
        if skill:
            call["skill"] = skill
    return billable(calls)


def _words(text: str) -> list[str]:
    # Treat "Sonnet 5.5" and the version in its API ID as the same single qualifier.
    return re.findall(r"\d+[.-]\d+|[a-z0-9']+", (text or "").lower().replace("’", "'"))


def _agents() -> dict[str, str]:
    """Lowercased name or display name → agent id."""
    found: dict[str, str] = {}
    for agent in load_agents().values():
        found[agent.name.lower()] = agent.name
        if agent.display_name:
            found[agent.display_name.lower()] = agent.name
    return found


def _period(words: list[str], now: datetime | None = None) -> tuple[str, datetime | None]:
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ET)
    if "today" in words:
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        return "today", start
    if "week" in words:
        monday = local.date() - timedelta(days=local.weekday())
        return "this week", datetime(monday.year, monday.month, monday.day, tzinfo=ET)
    if "month" in words:
        return "this month", local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return "all time", None


def _skill_kind(text: str) -> str:
    for word in _words(text):
        kind = _SKILL_ALIASES.get(word)
        if kind:
            return kind
    return ""


def is_skill_cost(text: str) -> bool:
    """True for 'how much did that comps cost', not for a rehab bid or a house price."""
    lowered = " ".join(_words(text))
    asks = _ASK + ("what did", "what'd")
    if not any(phrase in lowered for phrase in asks):
        return False
    words = set(_words(text))
    if not (words & _COST or words & _SPENT):
        return False
    past = bool(words & {"did", "ran", "spent", "spend", "spending"}) or "run" in words
    if not past:
        return False
    if _skill_kind(text):
        return True
    return bool(words & (_LAST | {"skill", "skills"}))


def mentions(text: str) -> bool:
    """True when this message is about the team's model spend, including "do you track cost"."""
    if is_question(text):
        return True
    lowered = " ".join(_words(text))
    words = set(lowered.split())
    if words & _SPENT:
        return True
    return any(
        phrase in lowered
        for phrase in ("cost tracking", "track cost", "track spend", "tracking cost", "tracking spend")
    )


def is_question(text: str) -> bool:
    """True when the whole message is a spend question, not a work request that mentions money."""
    if is_skill_cost(text):
        return True
    lowered = " ".join(_words(text))
    words = lowered.split()
    if not words or not any(phrase in lowered for phrase in _ASK):
        return False
    spent = any(word in _SPENT for word in words)
    cost = any(word in _COST for word in words)
    if not spent and not cost:
        return False
    agents = _agents()
    subjects = set(agents) | set(_MODEL_ALIASES) | {"llm", "llms", "model", "models", "agent", "agents"}
    if cost and not spent and not any(word in subjects for word in words):
        return False
    unknown = [word for word in words if word not in _FILLER and word not in agents and word not in _MODEL_ALIASES]
    return len(unknown) <= 1


def _when(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _money(amount: float) -> str:
    if abs(amount) < 0.01:
        return f"${amount:.4f}"
    return f"${amount:.2f}"


def _matches(model: str, needles: list[str]) -> bool:
    spec = (model or "").lower().replace(".", "-")
    return all(needle.replace(".", "-") in spec for needle in needles)


def _kind_hit(stored: str, kind: str) -> bool:
    folder = (stored or "").lower()
    if not folder:
        return False
    if not kind:
        return True
    return folder in _SKILL_FOLDERS.get(kind, set())


def _skill_report(
    rows: list[dict],
    kind: str,
    want_last: bool,
    scope: list[str],
    start: datetime | None,
    label: str,
) -> str:
    """Model cost for one skill. 'that comps' is the latest run, not the lifetime total."""
    hits: list[tuple[datetime | None, str, float]] = []
    for row in rows:
        finished = _when(row.get("finished_at"))
        if start and (finished is None or finished < start):
            continue
        who = str(row.get("agent") or "")
        if scope and who not in scope:
            continue
        calls = [c for c in (row.get("calls") or []) if isinstance(c, dict)]
        cost = 0.0
        matched = False
        if calls:
            for call in calls:
                stored = str(call.get("skill") or row.get("skill") or "")
                if not _kind_hit(stored, kind):
                    continue
                matched = True
                cost += float(call.get("cost_usd") or 0)
        elif _kind_hit(str(row.get("skill") or ""), kind):
            matched = True
            cost += float(row.get("cost_usd") or 0)
        if matched:
            hits.append((finished, who, cost))
    title = _SKILL_LABEL.get(kind, "run")
    who = scope[0].title() if len(scope) == 1 else ""
    subject = f"{who}'s {title}" if who else title
    if not hits:
        return f"Nothing recorded yet for {subject}. A run from here on keeps its own cost."
    hits.sort(key=lambda item: item[0] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    if want_last:
        newest = hits[0]
        if newest[2] <= 0:
            whose = f"{who}'s last" if who else "The last"
            return (
                f"{whose} {title} run didn't save a model charge. "
                "New runs keep their own cost."
            )
        anchor = newest[0] or datetime.min.replace(tzinfo=timezone.utc)
        hits = [
            hit for hit in hits
            if hit[2] > 0 and hit[0] and anchor - hit[0] <= timedelta(minutes=15)
        ] or [newest]
        total = sum(hit[2] for hit in hits)
        whose = f"{who}'s last" if who else "Last"
        if len(hits) == 1:
            return f"{whose} {title} run: {_money(total)}."
        return f"{whose} {title} run: {_money(total)} across {len(hits)} charges."
    priced = [hit for hit in hits if hit[2] > 0]
    if not priced:
        return (
            f"{subject} shows up {len(hits)} times, and none of those saved a model charge. "
            "New runs keep their own cost."
        )
    total = sum(hit[2] for hit in priced)
    charge = "charge" if len(priced) == 1 else "charges"
    head = f"{who}'s {title}" if who else title[:1].upper() + title[1:]
    return f"{head}, {label}: {_money(total)} across {len(priced)} {charge}."


def report(rows: list[dict], text: str, now: datetime | None = None, speaker: str = "") -> str:
    """One Discord-sized answer for this question, from finished-task rows."""
    words = _words(text)
    agents = _agents()
    named = []
    for word in words:
        agent = agents.get(word)
        if agent and agent not in named:
            named.append(agent)
    kind = _skill_kind(text)
    want_last = any(word in _LAST for word in words)
    scope = list(named)
    if not scope and speaker and not (set(words) & _TEAM):
        if set(words) & _SELF or kind or want_last:
            scope = [speaker]
    label, start = _period(words, now)
    if kind or (want_last and is_skill_cost(text) and not kind):
        return _skill_report(rows, kind, want_last, scope, start, label)
    if scope and not named:
        named = scope
    needles = [_MODEL_ALIASES[word] for word in words if word in _MODEL_ALIASES]
    unknown = [word for word in words if word not in _FILLER and word not in agents and word not in _MODEL_ALIASES]
    if len(unknown) == 1:
        needles.append(unknown[0])

    by_agent: dict[str, float] = {}
    agent_tasks: dict[str, set] = {}
    by_model: dict[str, float] = {}
    for row in rows:
        finished = _when(row.get("finished_at"))
        if start and finished and finished < start:
            continue
        if start and finished is None:
            continue
        task_agent = str(row.get("agent") or "")
        total = float(row.get("cost_usd") or 0)
        calls = row.get("calls") or []
        accounted = 0.0
        seen: set[str] = set()
        for call in calls:
            if not isinstance(call, dict):
                continue
            who = str(call.get("agent") or task_agent)
            cost = float(call.get("cost_usd") or 0)
            accounted += cost
            model = str(call.get("model") or "")
            if named and who not in named:
                continue
            if needles and not _matches(model, needles):
                continue
            by_agent[who] = by_agent.get(who, 0.0) + cost
            by_model[model or "Earlier tasks, model not recorded"] = by_model.get(model or "Earlier tasks, model not recorded", 0.0) + cost
            seen.add(who)
        gap = total - accounted
        # Voice/task totals can be rounded to four places. Don't turn that rounding
        # into a phantom historical model charge (or credit) next to precise calls.
        if gap > (0.00005 if calls else 0) and not needles:
            who = task_agent
            if not named or who in named:
                by_agent[who] = by_agent.get(who, 0.0) + gap
                by_model["Earlier tasks, model not recorded"] = by_model.get("Earlier tasks, model not recorded", 0.0) + gap
                seen.add(who)
        for who in seen:
            agent_tasks.setdefault(who, set()).add(row.get("id"))

    if not by_agent and not by_model:
        who = _subject(named, needles, unknown)
        return f"Nothing recorded for {who}{label}." if who else f"Nothing recorded yet ({label})."

    who = _subject(named, needles, unknown)
    lines = [f"{who}, {label}." if who else f"{label[:1].upper()}{label[1:]}."]
    show_agents = not named or len(by_agent) > 1
    show_models = not needles or len(by_model) > 1
    if named and needles:
        show_agents = False
        show_models = len(by_model) > 1
    if show_agents:
        for agent, amount in sorted(by_agent.items(), key=lambda item: -item[1]):
            tasks = len(agent_tasks.get(agent) or ())
            task_word = "task" if tasks == 1 else "tasks"
            lines.append(f"{agent.title()} — {_money(amount)} across {tasks} {task_word}")
    if show_models:
        if show_agents:
            lines.append("")
        for model, amount in sorted(by_model.items(), key=lambda item: -item[1]):
            lines.append(f"{model} — {_money(amount)}")
    total = sum(by_agent.values()) if by_agent else sum(by_model.values())
    if len(lines) > 2 or (show_agents and show_models):
        lines.append(f"Total — {_money(total)}")
    elif len(lines) == 1:
        lines.append(f"Total — {_money(total)}")
    return "\n".join(lines)


def _subject(named: list[str], needles: list[str], unknown: list[str]) -> str:
    parts = [name.title() for name in named]
    shown = " ".join(needles).replace(":", "") if needles else (unknown[0] if unknown else "")
    if shown:
        parts.append(shown.title())
    if len(parts) == 2:
        return f"{parts[0]} on {parts[1]}"
    return parts[0] if parts else ""


def note(text: str, speaker: str = "") -> str:
    """Ledger text to put in the prompt when the message is about spend. Empty otherwise."""
    if not mentions(text):
        return ""
    try:
        body = report(bus.finished_costs(), text, speaker=speaker)
    except Exception as e:  # noqa: BLE001 — the agent still has to answer the question
        print(f"[spend] ledger read failed: {e}", flush=True)
        body = "I couldn't read the spend ledger."
    return (
        "Spend ledger. This is model cost, by agent, by model, and by skill run. "
        "Every agent tracks it, not only Atlas. "
        "A comps, rehab, KPI, doors, or lookup question is that skill's cost. "
        "'That' means the latest run. Answer from these figures. "
        "Never say you don't have cost tracking.\n"
        + body
    )


def tool(speaker: str = ""):
    """Every agent gets this. A follow-up like "and the comps?" reads the ledger again."""
    from .skills import Tool

    def run(args: dict) -> dict:
        question = str(args.get("question") or "how much have I spent")
        try:
            return {"ok": True, "ledger": report(bus.finished_costs(), question, speaker=speaker)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    return Tool(
        name="spend",
        skill="",
        schema={
            "name": "spend",
            "description": (
                "Read the model-cost ledger. Every agent has this, not only Atlas. "
                "Use it when asked what you, a teammate, a model, or a skill run has cost: "
                "comps, rehab, KPI, doors to deal, a record lookup, or the last run. "
                "You do track it. Answer from the ledger text. Never say you don't."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": (
                            "The spend question in plain words, such as "
                            "'how much did that comps run cost' or "
                            "'how much have I spent this month'."
                        ),
                    }
                },
            },
        },
        run=run,
    )


def _mentioned(room: Room, text: str) -> list[str]:
    """Agents named anywhere in a cost question, not only at the front."""
    found: list[str] = []
    agents = _agents()
    for word in _words(text):
        agent = agents.get(word)
        if agent and agent in room.members and agent not in found:
            found.append(agent)
    return found


def answer(room: Room, channel_id: str, text: str, reply_to: str | None) -> None:
    """Post the ledger. The named agent says it; in their own room, they do."""
    called = named_members(room, text) if room.kind == "team" else []
    if len(called) != 1:
        named = _mentioned(room, text)
        if len(named) == 1:
            called = named
    speaker = called[0] if len(called) == 1 else (room.lead or "")
    if not speaker or not channel_id:
        return
    # Their channel, or a question aimed at one agent, is that agent's numbers.
    # #general "how much have we spent" stays the whole team.
    scope = speaker if room.kind == "agent" or len(called) == 1 else ""
    try:
        body = report(bus.finished_costs(), text, speaker=scope)
    except Exception as e:  # noqa: BLE001 — a ledger miss should still answer the question
        print(f"[spend] ledger read failed: {e}", flush=True)
        body = "I couldn't read the spend ledger."
    chat.post(channel_id, body, agent=speaker, reply_to=reply_to)
