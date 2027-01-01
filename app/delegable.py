"""Reviewed read-only entry points that let one agent run another agent's newer skill.

A skill with no rule in app/jobs.py can't be delegated until someone reviews one read-only function in its
scripts and lists it here. The list lives in the core, so nothing a skill says about itself (SKILL.md, its
adapter's schema, config.json) can open it up.

Each entry pins the exact scripts that were reviewed, names the one function that runs, and lists every input
it takes with a safe default. Delegated work calls that function directly. The adapter isn't used, and any
input that isn't listed is refused.

To add one, read the function, confirm it only reads, then record `fingerprint.tree(<skill>/scripts)` as
`reviewed`. `python -c "from pathlib import Path; from app.fingerprint import tree; print(tree(Path('Skills/<category>/<skill>/scripts')))"`
prints it. Editing those scripts closes the entry until it's reviewed again.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import fingerprint


@dataclass(frozen=True)
class Input:
    kind: type  # str, int, float or bool. No nested values.
    default: object = None
    required: bool = False
    choices: tuple = ()
    low: float | None = None
    high: float | None = None
    longest: int = 200


@dataclass(frozen=True)
class Entry:
    script: str  # inside the skill's scripts/ folder
    function: str
    reviewed: str  # fingerprint.tree of the scripts/ folder that was reviewed
    inputs: dict[str, Input] = field(default_factory=dict)
    fixed: dict = field(default_factory=dict)  # always passed as written; callers can't set them


ENTRIES: dict[str, Entry] = {
    # The template skill: counts the account's tags and returns the biggest.
    "example-tag-report": Entry(
        script="tag_report.py", function="run_safely", reviewed="376c788b3e733d4b",
        inputs={"search": Input(str, "", longest=80), "limit": Input(int, 10, low=1, high=25)},
    ),
}


_LOADED: dict[Path, str] = {}


def entry(skill: str, skills_dir: Path | None = None) -> Entry | None:
    """This skill's reviewed entry. With a folder, only while the installed scripts are the reviewed ones."""
    found = ENTRIES.get(skill or "")
    if found is None or skills_dir is None:
        return found
    return found if fingerprint.tree(Path(skills_dir) / skill / "scripts") == found.reviewed else None


def _value(skill: str, name: str, spec: Input, value):
    ok = (isinstance(value, (int, float)) and not isinstance(value, bool) if spec.kind is float
          else type(value) is spec.kind)
    if not ok:
        raise ValueError(f"{name} for {skill} has to be {spec.kind.__name__}.")
    if spec.choices and value not in spec.choices:
        raise ValueError(f"{name} for {skill} has to be one of: {', '.join(map(str, spec.choices))}.")
    if isinstance(value, str):
        value = value.strip()
        if len(value) > spec.longest:
            raise ValueError(f"{name} for {skill} is too long.")
    elif spec.kind in (int, float) and (spec.low is not None and value < spec.low
                                        or spec.high is not None and value > spec.high):
        raise ValueError(f"{name} for {skill} has to be between {spec.low} and {spec.high}.")
    return value


def inputs(skill: str, args: dict, skills_dir: Path | None = None) -> dict:
    """Exactly what the reviewed function gets. The same check runs when work is queued and when it starts."""
    found = entry(skill, skills_dir)
    if found is None:
        raise ValueError(unavailable(skill))
    args = dict(args or {})
    for name, fixed in found.fixed.items():
        if name in args:
            given = args.pop(name)
            if type(given) is not type(fixed) or given != fixed:
                raise ValueError(f"{name} can't be changed when {skill} is delegated.")
    if extra := set(args) - set(found.inputs):
        raise ValueError(f"{skill} doesn't take {', '.join(sorted(map(str, extra)))} when delegated. "
                         f"Allowed inputs: {', '.join(found.inputs) or 'none'}.")
    out = {}
    for name, spec in found.inputs.items():
        if name in args:
            out[name] = _value(skill, name, spec, args[name])
        elif spec.required:
            raise ValueError(f"Missing {name} for {skill}.")
        else:
            out[name] = spec.default
    return {**out, **found.fixed}


def unavailable(skill: str) -> str:
    return (f"No delegated read policy for this tool. {skill or 'It'} has no reviewed read-only entry point, "
            "so only the operator can run it, by asking the teammate who has it.")


def describe(skill: str) -> str:
    found = ENTRIES[skill]
    return ", ".join(f"{n} ({s.kind.__name__})" for n, s in found.inputs.items()) or "no inputs"


def run(agent, skill: str, args: dict) -> dict:
    """Call the reviewed function itself, inside this agent's skill gate with nothing to spend."""
    from . import skills

    values = inputs(skill, args, agent.skills_dir)
    found = ENTRIES[skill]
    path = (Path(agent.skills_dir) / skill / "scripts" / found.script).resolve()
    if _LOADED.get(path) != found.reviewed:
        # A module loaded before these scripts were in place could be other code.
        for cached in [p for p in skills._modules if path.parent in p.parents]:
            skills._modules.pop(cached, None)
        _LOADED[path] = found.reviewed
    module = skills._load_module(path)
    with skills.skill_gate.allowed({skill}, dict.fromkeys(agent.installed_skills(), 0)), skills.skill_gate.step(skill):
        return getattr(module, found.function)(**values)
