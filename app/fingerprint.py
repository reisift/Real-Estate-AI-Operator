"""What an agent's copy of a skill is made of, so a change anywhere in it is noticed.

An assignment (one agent holding one skill) depends on more than its folder: the adapter in
app/skills.py, the shared libraries in clients/ its scripts import, the agent's settings for it,
and every skill it runs as a step or whose paid pull it shares. `parts()` hashes each piece; `revision()` is the short hash
approvals, queued jobs and batches are bound to. scripts/assignments.py compares these with
reference/assignments.lock and names the assignments a change touched.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
import types
from collections.abc import Callable
from pathlib import Path, PurePath

from .config import REPO_ROOT
from .registry import Agent

CLIENTS = REPO_ROOT / "clients"
_SKIP = {"__pycache__"}
_ast_cache: dict[Path, tuple[float, ast.Module | None]] = {}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def file_order(folder: PurePath) -> Callable[[PurePath], tuple[list[str], str]]:
    """Sort key for a folder's files. Plain path sorting ignores case on Windows but not on Linux."""
    def key(path: PurePath) -> tuple[list[str], str]:
        name = path.relative_to(folder).as_posix()
        return name.lower().split("/"), name
    return key


def _files(folder: Path) -> list[Path]:
    found = (p for p in folder.rglob("*") if p.is_file() and not _SKIP & set(p.parts))
    return sorted(found, key=file_order(folder))


def tree(folder: Path) -> str:
    """Every file in a folder, names and bytes. Line endings don't count."""
    digest = hashlib.sha256()
    for path in _files(folder) if folder.is_dir() else []:
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:16]


def _parse(path: Path) -> ast.Module | None:
    mtime = path.stat().st_mtime
    cached = _ast_cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        module = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        module = None
    _ast_cache[path] = (mtime, module)
    return module


def _imports(module: ast.Module | None) -> set[str]:
    if module is None:
        return set()
    if hasattr(module, "imported"):  # walked once; _parse returns a new module when the file changes
        return module.imported
    names: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    module.imported = names
    return names


def clients_used(scripts: list[Path]) -> list[str]:
    """clients/*.py the scripts import, directly or through another client."""
    found: set[str] = set()
    todo = [m for s in scripts for m in _imports(_parse(s))]
    while todo:
        name = todo.pop()
        path = CLIENTS / f"{name}.py"
        if name in found or not path.is_file():
            continue
        found.add(name)
        todo.extend(_imports(_parse(path)))
    return sorted(found)


def skill_names(*extra: Path) -> set[str]:
    canonical = {p.parent.name for p in (REPO_ROOT / "Skills").glob("*/*/SKILL.md")}
    return canonical | {p.parent.name for root in extra for p in root.glob("*/SKILL.md")}


def steps(folder: Path) -> list[str]:
    """Skills a playbook runs as steps: the skill names in a script that checks clients/skill_gate.py."""
    known = skill_names(folder.parent) - {folder.name}
    named: set[str] = set()
    for script in _files(folder / "scripts"):
        module = _parse(script) if script.suffix == ".py" else None
        if module is None or "skill_gate" not in _imports(module):
            continue
        for node in ast.walk(module):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in known:
                named.add(node.value)
    return sorted(named)


def _helpers(fn: types.FunctionType, module: types.ModuleType) -> list[types.FunctionType]:
    """The adapter and every app/skills.py function it calls, so a shared helper counts too."""
    seen: dict[str, types.FunctionType] = {}
    todo = [fn]
    while todo:
        current = todo.pop()
        if current.__name__ in seen:
            continue
        seen[current.__name__] = current
        codes = [current.__code__]
        while codes:
            code = codes.pop()
            for name in code.co_names:
                other = getattr(module, name, None)
                if isinstance(other, types.FunctionType) and other.__module__ == module.__name__:
                    todo.append(other)
            codes.extend(c for c in code.co_consts if isinstance(c, types.CodeType))
    return [seen[k] for k in sorted(seen)]


def adapter(skill: str) -> str:
    from . import skills

    fn = skills._ADAPTERS.get(skill)
    if fn is None:
        return ""
    if not isinstance(fn, types.FunctionType):
        return _sha(inspect.getsource(type(fn)).encode())
    module = inspect.getmodule(fn)
    parts = [inspect.getsource(f) for f in _helpers(fn, module)]
    for extra in skills._COMPANIONS.get(skill, ()):  # a second tool on the same skill
        parts += [inspect.getsource(f) for f in _helpers(extra, module)]
    if skill in ("datasift-skip-trace", "smartskip-skip-trace", "directskip-skip-trace", "trestleiq-number-score"):
        parts.append((REPO_ROOT / "app" / "trace_chat.py").read_text(encoding="utf-8"))
    return _sha("\n".join(parts).encode())


def _access(agent: Agent, skill: str) -> str:
    """This agent's settings for a skill, as they apply right now."""
    if not (agent.skills_dir / skill).is_dir():
        return ""
    settings = {**agent.assignment(skill), "opens": agent.opens_for(skill), "on": agent.assigned(skill)}
    return _sha(json.dumps(settings, sort_keys=True).encode())


def parts(agent: Agent, skill: str, _above: frozenset = frozenset()) -> dict[str, str]:
    """Each piece of this assignment, hashed. Missing pieces hash to ''.

    A step counts whole: its files, adapter, clients and this agent's settings for it. A skill
    whose paid pull is shared counts by its settings; the shared code is already a client."""
    from . import skills

    folder = agent.skills_dir / skill
    scripts = [p for p in _files(folder / "scripts") if p.suffix == ".py"] if folder.is_dir() else []
    settings = {**agent.assignment(skill), "opens": agent.opens_for(skill)}
    out = {
        "installed": tree(folder),
        "adapter": adapter(skill),
        "settings": _sha(json.dumps(settings, sort_keys=True).encode()),
    }
    for name in clients_used(scripts):
        out[f"client:{name}"] = _sha((CLIENTS / f"{name}.py").read_bytes().replace(b"\r\n", b"\n"))
    for step in steps(folder) if folder.is_dir() else []:
        child = {} if step in _above else {**parts(agent, step, _above | {skill}), "access": _access(agent, step)}
        out[f"step:{step}"] = _sha(json.dumps(child, sort_keys=True).encode()) + ("" if agent.assigned(step) else ":off")
    for shared in skills.skill_gate.SHARED_PULLS.get(skill, ()):
        out[f"shares:{shared}"] = _access(agent, shared)
    return out


def revision(agent: Agent, skill: str) -> str:
    """One short hash of parts(). Empty when the skill isn't installed on this agent."""
    if not (agent.skills_dir / skill).is_dir():
        return ""
    return _sha(json.dumps(parts(agent, skill), sort_keys=True).encode())
