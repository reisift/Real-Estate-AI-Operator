"""The offline tests each skill must pass before its assignments are locked, and the runner that proves they ran.

    python scripts/skill_tests.py                    # every skill: which declared tests ran its code
    python scripts/skill_tests.py rehab-estimator    # one skill

reference/skill-tests.yaml names the tests for each skill. A skill passes when its declared tests
exist, at least one ran, none failed or was skipped, and they called functions in the same script
the agent has installed. A test that only mentions a skill's name proves nothing about it.
scripts/assignments.py accept and scripts/check.py both use this.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
for _path in (REPO / "clients", REPO, SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from skill_paths import find_skill_dir, iter_skill_dirs  # noqa: E402

DECLARED = REPO / "reference" / "skill-tests.yaml"
_TOOL = 4  # a free sys.monitoring slot


def declared() -> dict[str, list[str]]:
    data = yaml.safe_load(DECLARED.read_text(encoding="utf-8")) if DECLARED.is_file() else {}
    return {str(k): [str(t) for t in v] if isinstance(v, list) else [] for k, v in (data or {}).items()}


def undeclared(skills: list[str], tests: dict[str, list[str]] | None = None) -> list[str]:
    tests = declared() if tests is None else tests
    return [f"{s} has no offline tests in reference/skill-tests.yaml, so nothing proves it works" for s in skills
            if not tests.get(s)]


def _cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _cases(item)
        else:
            yield item


def _skill_of(filename: str) -> tuple[str, str] | None:
    """(skill, script path inside the skill) for a file in Skills/, an installed copy in agents/, or the
    same skill in a scratch team under .cache/ (scripts/starter_team.py). _same_script still compares the content."""
    try:
        parts = Path(filename).resolve().relative_to(REPO).parts
    except (ValueError, OSError):
        return None
    if parts[:1] == ("Skills",) and len(parts) > 4 and parts[3] == "scripts":
        return parts[2], "/".join(parts[3:])
    if parts[:1] == (".cache",) and "agents" in parts:
        parts = parts[parts.index("agents"):]
    if parts[:1] == ("agents",) and parts[2:4] == (".claude", "skills") and len(parts) > 6 and parts[5] == "scripts":
        return parts[4], "/".join(parts[5:])
    return None


def _digest(path: Path) -> str:
    """A script's content. Line endings don't count."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class _Result(unittest.TextTestResult):
    """Notes which skill scripts each test called into."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.now, self.report, self._seen = "", {}, {}

    def _called(self, code, _offset):
        name = code.co_filename
        if name not in self._seen:
            # Read while it runs: a scratch team's copy is gone by the time anyone compares it.
            self._seen[name] = _digest(Path(name)) if _skill_of(name) else ""
        if self.now and self._seen[name] and code.co_name != "<module>":
            frame = sys._getframe(1)
            while frame:
                if frame.f_code.co_name == "<module>" and frame.f_code.co_filename == name:
                    return None  # a helper the script calls while it's being imported proves nothing
                frame = frame.f_back
            self.report[self.now]["files"][name] = self._seen[name]
        return sys.monitoring.DISABLE

    def startTest(self, test):  # noqa: N802
        super().startTest(test)
        self.now = test.id()
        self.report[self.now] = {"outcome": "passed", "why": "", "files": {}}
        sys.monitoring.restart_events()

    def stopTest(self, test):  # noqa: N802
        self.now = ""
        super().stopTest(test)

    def _mark(self, test, outcome: str, why: str = "") -> None:
        row = self.report.setdefault(test.id(), {"outcome": "", "why": "", "files": {}})
        row.update(outcome=outcome, why=why)

    def addError(self, test, err):  # noqa: N802
        super().addError(test, err)
        self._mark(test, "failed", str(err[1])[:300])

    def addFailure(self, test, err):  # noqa: N802
        super().addFailure(test, err)
        self._mark(test, "failed", str(err[1])[:300])

    def addSubTest(self, test, subtest, err):  # noqa: N802
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._mark(test, "failed", str(err[1])[:300])

    def addSkip(self, test, reason):  # noqa: N802
        super().addSkip(test, reason)
        self._mark(getattr(test, "test_case", test), "skipped", reason)

    def addExpectedFailure(self, test, err):  # noqa: N802
        super().addExpectedFailure(test, err)
        self._mark(test, "failed", "marked as an expected failure")

    def addUnexpectedSuccess(self, test):  # noqa: N802
        super().addUnexpectedSuccess(test)
        self._mark(test, "failed", "marked as an expected failure, but passed")


def run(names: list[str]) -> tuple[dict[str, dict], str]:
    """Run tests by dotted name (a module, class or method in scripts/), each once, in this process.
    Returns {test id: outcome, why, files: {script: content hash}} and the printed output."""
    suite, seen = unittest.TestSuite(), set()
    for case in _cases(unittest.defaultTestLoader.loadTestsFromNames(names)):
        if case.id() not in seen:
            seen.add(case.id())
            suite.addTest(case)
    out = io.StringIO()
    results: list[_Result] = []

    def make(*args, **kwargs):
        results.append(_Result(*args, **kwargs))
        sys.monitoring.register_callback(_TOOL, sys.monitoring.events.PY_START, results[0]._called)
        return results[0]

    sys.monitoring.use_tool_id(_TOOL, "skill-tests")
    sys.monitoring.set_events(_TOOL, sys.monitoring.events.PY_START)
    try:
        with redirect_stderr(out), redirect_stdout(out):
            unittest.TextTestRunner(stream=out, verbosity=0, resultclass=make).run(suite)
    finally:
        sys.monitoring.set_events(_TOOL, 0)
        sys.monitoring.register_callback(_TOOL, sys.monitoring.events.PY_START, None)
        sys.monitoring.free_tool_id(_TOOL)
    return results[0].report, out.getvalue()


def run_apart(names: list[str], **settings: str) -> tuple[dict[str, dict], str]:
    """run() in a fresh process with no service keys, no .env and an in-memory queue."""
    keep = {k: v for k, v in os.environ.items()
            if not any(mark in k.upper() for mark in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DATABASE_URL"))}
    env = {**keep, "MEMORY_BUS": "1", "PYTHON_DOTENV_DISABLED": "1", "PYTHONIOENCODING": "utf-8", **settings}
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        done = subprocess.run([sys.executable, __file__, "--report", str(report), *names], cwd=REPO, env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if not report.is_file():
            return {}, (done.stdout + done.stderr)[-4000:] or "the test run ended without a report"
        data = json.loads(report.read_text(encoding="utf-8"))
    return data["tests"], data["output"]


def _covers(test_id: str, name: str) -> bool:
    return test_id == name or test_id.startswith(name + ".")


def _same_script(ran: str, folder: Path, inside: str) -> bool:
    return (folder / inside).is_file() and ran == _digest(folder / inside)


def gaps(skill: str, folder: Path, report: dict[str, dict], tests: dict[str, list[str]] | None = None) -> list[str]:
    """Why these results don't prove the skill copy in `folder` works. Empty means they do."""
    names = (declared() if tests is None else tests).get(skill) or []
    if not names:
        return undeclared([skill], {})
    out, mine = [], {}
    for name in names:
        got = {k: v for k, v in report.items() if _covers(k, name)}
        if not got:
            out.append(f"{skill}: {name} ran no tests")
        mine.update(got)
    for test_id, row in mine.items():
        if row["outcome"] != "passed":
            out.append(f"{skill}: {test_id} {row['outcome']}" + (f" ({row['why']})" if row["why"] else ""))
    if not out and any((folder / "scripts").rglob("*.py")):
        ran = [(digest, _skill_of(f)) for row in mine.values() for f, digest in row["files"].items()]
        if not any(at and at[0] == skill and _same_script(digest, folder, at[1]) for digest, at in ran):
            out.append(f"{skill}: its declared tests never ran the code in {folder.relative_to(REPO).as_posix()}/scripts")
    return out


def main(argv: list[str]) -> int:
    if argv[:1] == ["--report"]:
        tests, output = run(argv[2:])
        Path(argv[1]).write_text(json.dumps({"tests": tests, "output": output}), encoding="utf-8")
        return 0
    tests = declared()
    skills = argv or [f.name for f in iter_skill_dirs(REPO)]
    report, output = run_apart(sorted({n for s in skills for n in tests.get(s, [])})) if any(
        tests.get(s) for s in skills) else ({}, "")
    bad = 0
    for skill in skills:
        folder = find_skill_dir(REPO, skill)
        found = gaps(skill, folder, report, tests) if folder else [f"No Skills/<category>/{skill}"]
        ran = sum(1 for t in report if any(_covers(t, n) for n in tests.get(skill, [])))
        print(f"{skill}: " + ("; ".join(found) if found else f"{ran} test(s) passed"))
        bad += bool(found)
    if bad and not report and output:
        print(output)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
