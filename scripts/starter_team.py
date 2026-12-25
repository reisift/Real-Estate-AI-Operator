"""The starter's five employees in a scratch folder, for tests that need a team they can count on.

    def setUpModule():
        starter_team.use()

A customer switches skills off, moves them, renames a schedule or hires someone. A test that proves
a skill's script works can't depend on Quinn still holding it, so it runs on this copy: the settings
come from starter_team.yaml, the skills from what's installed in agents/ now. The scripts are the
installed ones byte for byte, which is what scripts/skill_tests.py checks before anything is locked.
Whether *this* team is safe as it stands is scripts/test_live_team.py.
"""
from __future__ import annotations

import atexit
import contextlib
import copy
import os
import shutil
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from app import config  # noqa: E402
from app.registry import Agent, load_agents  # noqa: E402
from skill_paths import find_skill_dir  # noqa: E402

TEAM = ROOT / "scripts" / "starter_team.yaml"
_built: dict[Path, Path] = {}


def team() -> dict[str, dict]:
    return yaml.safe_load(TEAM.read_text(encoding="utf-8"))


def installed_copy(skill: str, owner: str, agents: dict[str, Agent]) -> Path:
    """The owner's installed copy, else another employee's, else the definition nobody holds yet."""
    for name in (owner, *sorted(agents)):
        if name in agents and skill in agents[name].installed_skills():
            return agents[name].skills_dir / skill
    folder = find_skill_dir(ROOT, skill)
    if folder is None:
        raise FileNotFoundError(f"{skill} isn't installed on anyone and isn't in Skills/")
    return folder


def build(base: Path, change: Callable[[dict[str, dict]], None] | None = None) -> Path:
    """Write the team under base/agents and return that folder. `change` edits the settings first."""
    spec, live = copy.deepcopy(team()), load_agents()
    if change:
        change(spec)
    folder = base / "agents"
    for name, settings in spec.items():
        settings = dict(settings)
        home = folder / name
        home.mkdir(parents=True)
        for skill in settings.pop("skills", []):
            shutil.copytree(installed_copy(skill, name, live), home / ".claude" / "skills" / skill,
                            ignore=shutil.ignore_patterns("__pycache__"))
        (home / "agent.yaml").write_text(yaml.safe_dump(settings, sort_keys=False, allow_unicode=True), encoding="utf-8")
        (home / "CLAUDE.md").write_text(f"# {settings.get('display_name', name)}\n\n{settings.get('role', '')}\n",
                                        encoding="utf-8")
    return folder


def _unlock(remove: Callable, path: str, _error: BaseException) -> None:
    """Windows won't delete a folder copied from a read-only one until that's cleared."""
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
        remove(path)


def scratch() -> Path:
    """A folder in .cache/ (gitignored, inside the checkout so skill scripts find clients/), gone at exit."""
    (ROOT / ".cache").mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="starter-", dir=ROOT / ".cache"))
    atexit.register(shutil.rmtree, base, onexc=_unlock)
    return base


def pointed_at(folder: Path):
    """Every load_agents() in this process and the ones it starts reads `folder`."""
    return _Pointed(folder)


class _Pointed:
    def __init__(self, folder: Path):
        # config reads the employee names once, when it's imported, so they're pointed there too.
        names = tuple(sorted(p.name for p in folder.iterdir() if (p / "agent.yaml").is_file()))
        self.patches = [patch.multiple(config, AGENTS_DIR=str(folder), DISCORD_AGENTS=names,
                                       DISCORD_BOT_TOKENS=dict.fromkeys(names, "")),
                        patch.dict(os.environ, {"AGENTS_DIR": str(folder)})]

    def __enter__(self):
        for p in self.patches:
            p.start()

    def __exit__(self, *_):
        for p in reversed(self.patches):
            p.stop()


def use() -> None:
    """Call from setUpModule: this module's tests see the starter team, and the next module doesn't."""
    live = (config.REPO_ROOT / config.AGENTS_DIR).resolve()
    if live not in _built:
        _built[live] = build(scratch())
    unittest.enterModuleContext(pointed_at(_built[live]))
