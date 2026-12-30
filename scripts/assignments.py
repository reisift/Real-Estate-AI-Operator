"""Which agent/skill assignments a change touched, and accepting them after their tests pass.

    python scripts/assignments.py                 # list assignments that differ from the lock, exit 1 if any
    python scripts/assignments.py accept          # run every changed one's tests, then lock them
    python scripts/assignments.py accept roma/underwrite atlas/market-analysis
    python scripts/assignments.py accept roma/underwrite --expect=roma/underwrite=<revision>

--expect locks nothing unless that assignment is still at the revision the caller checked.

An assignment is one agent holding one skill. Its fingerprint (app/fingerprint.py) covers the
installed copy, the adapter in app/skills.py, the clients/ libraries its scripts import, the
agent's settings for it in agent.yaml, and the skills it runs as steps. reference/assignments.lock
is the last fingerprint whose tests passed. accept locks nothing unless the tests named in
reference/skill-tests.yaml ran, passed and called the installed script (scripts/skill_tests.py), and
scripts/test_live_team.py passed on the employees being accepted, with their settings as they are; a
removed assignment gets a check that nothing on that agent still needs it. A queued job, batch or approval made against an
older fingerprint pauses instead of running the new code.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

LOCK = REPO / "reference" / "assignments.lock"
# Run on the real team at every accept, for the employees being accepted.
TEAM_TESTS = ("test_live_team",)


def current() -> dict[str, dict]:
    from app import fingerprint
    from app.registry import load_agents

    out = {}
    for name, agent in sorted(load_agents().items()):
        for skill in sorted(agent.installed_skills()):
            parts = fingerprint.parts(agent, skill)
            out[f"{name}/{skill}"] = {"revision": fingerprint.revision(agent, skill), "parts": parts}
    return out


def locked() -> dict[str, dict]:
    if not LOCK.is_file():
        return {}
    return json.loads(LOCK.read_text(encoding="utf-8"))


def changes(now: dict | None = None, then: dict | None = None) -> dict[str, list[str]]:
    """assignment -> the pieces that differ from the lock. A new or removed assignment counts."""
    now = current() if now is None else now
    then = locked() if then is None else then
    out: dict[str, list[str]] = {}
    for key in sorted(set(now) | set(then)):
        if key not in then:
            out[key] = ["new assignment"]
        elif key not in now:
            out[key] = ["removed"]
        elif now[key]["revision"] != then[key]["revision"]:
            a, b = now[key]["parts"], then[key].get("parts", {})
            out[key] = sorted(p for p in set(a) | set(b) if a.get(p) != b.get(p)) or ["revision"]
    return out


def _with_steps(agent, skill: str) -> list[str]:
    """The skill, every skill it runs as a step, and any skill whose paid pull it shares on this agent."""
    from app import fingerprint, skills

    held = set(agent.installed_skills())
    out, todo = [], [skill]
    while todo:
        name = todo.pop(0)
        if name not in out:
            out.append(name)
            todo.extend(fingerprint.steps(agent.skills_dir / name))
            todo.extend(s for s in skills.skill_gate.SHARED_PULLS.get(name, ()) if s in held)
    return out


def test_problems(keys: list[str]) -> list[str]:
    """Run each live assignment's declared tests and its steps' on what's installed. Empty means they prove it."""
    import skill_tests
    from app.registry import load_agents

    agents, declared = load_agents(), skill_tests.declared()
    needs = {key: _with_steps(agents[key.split("/", 1)[0]], key.split("/", 1)[1]) for key in keys}
    every = sorted({skill for skills in needs.values() for skill in skills})
    if missing := skill_tests.undeclared(every, declared):
        return missing
    names = sorted({name for skill in every for name in declared[skill]})
    print(f"Testing {len(keys)} assignment(s): {', '.join(names)}", flush=True)
    report, output = skill_tests.run_apart([*names, *TEAM_TESTS],
                                           LIVE_TEAM=",".join(sorted({key.split("/", 1)[0] for key in keys})))
    if not report:
        return ["No tests ran:\n" + output]
    out = [f"{test} failed ({row['why']})" for test, row in report.items() if row["outcome"] == "failed"]
    for name in TEAM_TESTS:
        rows = {t: row for t, row in report.items() if skill_tests._covers(t, name)}
        out.extend(f"{t} was skipped ({row['why']})" for t, row in rows.items() if row["outcome"] == "skipped")
        if not rows:
            out.append(f"{name} ran no tests")
    for key, skills in needs.items():
        agent = agents[key.split("/", 1)[0]]
        out.extend(f"{key}: {gap}" for skill in skills
                   for gap in skill_tests.gaps(skill, agent.skills_dir / skill, report, declared))
    print(f"{sum(r['outcome'] == 'passed' for r in report.values())} test(s) passed.")
    return list(dict.fromkeys(out))


def removal_problems(key: str) -> list[str]:
    """What still depends on an assignment that was taken off. There's no tool left to test."""
    from app import fingerprint, skills
    from app.registry import load_agents

    name, skill = key.split("/", 1)
    agent = load_agents().get(name)
    if agent is None:
        return []
    out = []
    where = f"agents/{name}/agent.yaml"
    if skill in agent.assignments:
        out.append(f"{key}: {where} still has settings for it under assignments:")
    if any(s.get("skill") == skill for s in agent.schedules):
        out.append(f"{key}: {where} still schedules it")
    for other in agent.installed_skills():
        if skill in fingerprint.steps(agent.skills_dir / other):
            out.append(f"{key}: {name}'s {other} runs it as a step")
        if skill in skills.skill_gate.SHARED_PULLS.get(other, ()):
            print(f"{name}'s {other} made paid pulls under {skill}'s limit too. Only {other}'s own limit holds now.")
    if any(tool.skill == skill for tool in skills.tools_for(agent)):
        out.append(f"{key}: {name} still has its tool")
    persona = agent.cwd / "CLAUDE.md"
    if persona.is_file() and f"`{skill}`" in persona.read_text(encoding="utf-8"):
        print(f"Check agents/{name}/CLAUDE.md: it still mentions `{skill}`.")
    return out


def behind(keys: list[str]) -> list[str]:
    """Assignments whose installed copy isn't the current Skills/ copy. A lock covers what's installed."""
    from app import fingerprint
    from app.registry import load_agents
    from skill_paths import find_skill_dir

    agents, out = load_agents(), []
    for key in keys:
        name, skill = key.split("/", 1)
        source = find_skill_dir(REPO, skill)
        if source and fingerprint.tree(source) != fingerprint.tree(agents[name].skills_dir / skill):
            out.append(key)
    return out


def accept(keys: list[str] | None = None, expect: dict[str, str] | None = None) -> int:
    now, then = current(), locked()
    if expect is not None:
        if not keys or set(expect) != set(keys):
            print("--expect needs one revision for each assignment named. Nothing locked.")
            return 1
        if moved := [k for k in keys if (now.get(k) or {}).get("revision") != expect[k]]:
            print(f"{', '.join(moved)} changed after it was checked. Nothing locked.")
            return 1
    if unknown := [k for k in keys or [] if k not in now and k not in then]:
        print(f"No such assignment: {', '.join(unknown)}. Use agent/skill, like roma/underwrite. Nothing locked.")
        return 1
    changed = changes(now, then)
    targets = [k for k in changed if not keys or k in keys]
    if not targets:
        print("Every assignment matches reference/assignments.lock.")
        return 0
    live, removed = [k for k in targets if k in now], [k for k in targets if k not in now]
    found = [p for key in removed for p in removal_problems(key)]
    if live:
        found += test_problems(live)
    after = current()
    if moved := [k for k in targets if after.get(k) != now.get(k)]:
        found.append(f"{', '.join(moved)} changed while the tests ran")
    if found:
        print("Not locked. reference/assignments.lock is unchanged:")
        for problem in found:
            print(f"  - {problem}")
        return 1
    lock = locked()
    for key in live:
        lock[key] = now[key]
    for key in removed:
        lock.pop(key, None)
    LOCK.write_text(json.dumps(lock, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"Locked {len(live)} assignment(s) and dropped {len(removed)} in reference/assignments.lock.")
    if old := behind(live):
        print("The lock covers the installed copy, which is older than Skills/ for: " + ", ".join(old))
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["accept"]:
        pins = [a.removeprefix("--expect=") for a in argv[1:] if a.startswith("--expect=")]
        keys = [a for a in argv[1:] if not a.startswith("--expect=")]
        if pins:
            return accept(keys, dict((p.split("=", 1) + [""])[:2] for p in pins))
        return accept(keys or None)
    changed = changes()
    if not changed:
        print("Every assignment matches reference/assignments.lock.")
        return 0
    for key, pieces in changed.items():
        print(f"{key}: {', '.join(pieces)}")
    print(f"\n{len(changed)} assignment(s) changed. Test and lock them: python scripts/assignments.py accept")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
