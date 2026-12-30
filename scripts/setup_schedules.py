"""Set when any agent's scheduled reports arrive, and the time zone their data is counted in.

    python scripts/setup_schedules.py                                   # list every schedule, daily ones first
    python scripts/setup_schedules.py --timezone America/Chicago --daily
    python scripts/setup_schedules.py --timezone America/Chicago --other
    python scripts/setup_schedules.py --at <agent>/<schedule>=08:30
    python scripts/setup_schedules.py --timezone America/Denver --only <agent>/<schedule> --dry-run

Nothing here names an agent or a skill. Schedules come from every agents/*/agent.yaml, and a report's
own time zone is any `timezone` setting in that skill's config.json.

--timezone changes the chosen schedules and the config.json of the skills they run. Then it reinstalls
those skills on whoever holds them and accepts only the assignments this change touched, including any
that run those skills as steps. Unrelated edits stay pending. If an affected assignment changed in some
other way too, it stops. A change that fails its tests is put back. It never adds a schedule, switches one on, or touches permissions.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

from skill_paths import find_skill_dir  # noqa: E402

from app import config, scheduler  # noqa: E402
from app.registry import Agent, load_agents  # noqa: E402

_ZONE_KEY = re.compile(r"(?:^|[_-])(?:time[_-]?zone|tz)$", re.I)
_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
RESTART = ("To pick this up, restart the team where it runs: locally, stop it with Ctrl+C and start it again "
           "with `python -m app.gateway`. In the cloud, commit and push to main (or run `fly deploy --ha=false -a <your-app>`).")


class Refused(Exception):
    pass


@dataclass
class Entry:
    agent: Agent
    index: int
    schedule: dict

    @property
    def key(self) -> str:
        return f"{self.agent.name}/{scheduler.schedule_id(self.agent, self.schedule)}"

    @property
    def skill(self) -> str:
        return str(self.schedule.get("skill") or "")

    @property
    def daily(self) -> bool:
        return scheduler._days(self.schedule) >= set(scheduler._DAYS)

    @property
    def zone(self) -> str:
        return str(self.schedule.get("timezone") or scheduler.DEFAULT_TZ)

    def line(self) -> str:
        days = "every day" if self.daily else ",".join(d for d in scheduler._DAYS if d in scheduler._days(self.schedule))
        off = "  (off)" if self.schedule.get("active") is False else ""
        data = ", ".join(sorted(set(zones_in(settings(self.skill)).values())))
        counted = f"  data counted in {data}" if data else ""
        return f"  {self.key:36} {self.schedule.get('at') or '09:00'} {self.zone}  {days}{counted}{off}"


def entries(agents: dict[str, Agent]) -> list[Entry]:
    return [Entry(a, i, s) for a in agents.values() for i, s in enumerate(a.schedules) if isinstance(s, dict)]


def listing(found: list[Entry]) -> str:
    if not found:
        return "No agent has a schedule. Add one with guides/HOW_TO_SCHEDULE_A_SKILL.md."
    out = []
    for title, group in (("Daily reports", [e for e in found if e.daily]),
                         ("Weekly and other schedules", [e for e in found if not e.daily])):
        if group:
            out += [f"{title}:", *(e.line() for e in group)]
    return "\n".join(out)


# ── The report's own time zone ────────────────────────────────────────────────

def config_path(skill: str) -> Path | None:
    folder = find_skill_dir(REPO, skill) if skill else None
    return folder / "config.json" if folder and (folder / "config.json").is_file() else None


def settings(skill: str) -> dict:
    path = config_path(skill)
    data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    return data if isinstance(data, dict) else {}


def _is_zone(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def zones_in(data: dict, prefix: str = "") -> dict[str, str]:
    """Every time zone setting in a skill's config, by its dotted path."""
    out = {}
    for key, value in data.items():
        if isinstance(value, dict):
            out.update(zones_in(value, f"{prefix}{key}."))
        elif _ZONE_KEY.search(key) and _is_zone(value):
            out[prefix + key] = value
    return out


def _set_zones(data: dict, zone: str) -> dict:
    for key, value in data.items():
        if isinstance(value, dict):
            _set_zones(value, zone)
        elif _ZONE_KEY.search(key) and _is_zone(value):
            data[key] = zone
    return data


def rezone(raw: str, zone: str) -> str:
    """config.json with its time zones replaced and everything else left as written."""
    want = _set_zones(json.loads(raw), zone)
    edited = re.sub(r'("([^"]+)"\s*:\s*")([^"]+)(")',
                    lambda m: m[1] + zone + m[4] if _ZONE_KEY.search(m[2]) and _is_zone(m[3]) else m[0], raw)
    return edited if json.loads(edited) == want else json.dumps(want, indent=2, ensure_ascii=False) + "\n"


# ── Editing agent.yaml in place ───────────────────────────────────────────────

def _node(mapping, key):
    return next((v for k, v in mapping.value if k.value == key), None)


def _written(key: str, value: str) -> str:
    return f'"{value}"' if key == "at" else value


def edit_schedules(raw: str, edits: dict[int, dict[str, str]]) -> str:
    """agent.yaml with these schedule fields set. Comments and every other setting stay as they are."""
    want = yaml.safe_load(raw)
    for index, fields in edits.items():
        want["schedules"][index].update(fields)
    items = _node(yaml.compose(raw), "schedules").value
    newline = "\r\n" if "\r\n" in raw else "\n"
    splices = []
    for index, fields in edits.items():
        item = items[index]
        added = []
        for key, value in fields.items():
            node = _node(item, key)
            if node is None:
                added.append(f"{key}: {_written(key, value)}")
            else:
                splices.append((node.start_mark.index, node.end_mark.index, _written(key, value)))
        if added:
            first = item.value[0][0].start_mark
            if item.flow_style:
                splices.append((first.index, first.index, "".join(f"{a}, " for a in added)))
            else:
                splices.append((first.index, first.index, "".join(a + newline + " " * first.column for a in added)))
    for start, end, text in sorted(splices, reverse=True):
        raw = raw[:start] + text + raw[end:]
    if yaml.safe_load(raw) != want:
        raise Refused("Couldn't edit agent.yaml safely. Change `at` and `timezone` under schedules: by hand.")
    return raw


# ── Planning and applying ─────────────────────────────────────────────────────

def _find(found: list[Entry], key: str) -> Entry:
    for entry in found:
        if entry.key == key:
            return entry
    raise Refused(f"No schedule '{key}'. Schedules: {', '.join(e.key for e in found) or 'none'}")


def plan(found: list[Entry], *, zone="", daily=False, other=False, only=(), at=()) -> dict[str, dict[str, str]]:
    """schedule key -> the fields to change. Refuses anything unclear before a file is touched."""
    if zone and not _is_zone(zone):
        raise Refused(f"Unknown time zone '{zone}'. Use a name like America/Chicago.")
    if (daily or other or only) and not zone:
        raise Refused("--daily, --other and --only choose schedules for --timezone.")
    chosen = [e for e in found if daily and e.daily or other and not e.daily]
    chosen += [_find(found, key) for key in only]
    changes: dict[str, dict[str, str]] = {}
    for pair in at:
        key, _, clock = pair.rpartition("=")
        entry = _find(found, key)
        match = _CLOCK.fullmatch(clock)
        if not match:
            raise Refused(f"'{clock}' isn't a 24-hour time like 08:30.")
        changes.setdefault(entry.key, {})["at"] = f"{int(match[1]):02d}:{match[2]}"
        if zone and not (daily or other or only):
            chosen.append(entry)
    if zone and not (daily or other or only or at):
        raise Refused("Say which schedules: --daily, --other, or --only <agent>/<schedule>.")
    for entry in chosen:
        changes.setdefault(entry.key, {})["timezone"] = zone
    moved = {e.skill for e in chosen if zones_in(settings(e.skill))}
    picked = {e.key for e in chosen}
    left = [e.key for e in found if e.skill in moved and e.key not in picked and e.zone != zone]
    if left:
        raise Refused(f"These run the same skill, and its data has one time zone: {', '.join(left)}. "
                      "Include them with --only.")
    return changes


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def files_for(found: list[Entry], changes: dict[str, dict[str, str]]) -> tuple[dict[Path, str], list[str]]:
    """New file contents, and the skills whose config changes."""
    out: dict[Path, str] = {}
    by_agent: dict[str, tuple[Agent, dict[int, dict[str, str]]]] = {}
    rezoned: dict[str, str] = {}
    for entry in found:
        fields = changes.get(entry.key)
        if not fields:
            continue
        diff = {k: v for k, v in fields.items() if entry.schedule.get(k) != v}
        if diff:
            by_agent.setdefault(entry.agent.name, (entry.agent, {}))[1][entry.index] = diff
        if "timezone" in fields and set(zones_in(settings(entry.skill)).values()) - {fields["timezone"]}:
            rezoned[entry.skill] = fields["timezone"]
    for agent, edits in by_agent.values():
        trial = copy.copy(agent)
        trial.schedules = [{**s, **edits.get(i, {})} for i, s in enumerate(agent.schedules)]
        if new := [p for p in scheduler.problems(trial) if p not in scheduler.problems(agent)]:
            raise Refused("; ".join(new))
        path = agent.cwd / "agent.yaml"
        out[path] = edit_schedules(_read(path), edits)
    for skill, zone in rezoned.items():
        path = config_path(skill)
        out[path] = rezone(_read(path), zone)
    return out, sorted(rezoned)


def _script(name: str, *args: str) -> bool:
    return subprocess.run([sys.executable, str(REPO / "scripts" / name), *args], cwd=REPO).returncode == 0


def _install(skill: str, agent: str) -> bool:
    return _script("install_skill.py", skill, agent)


_PINS: dict[str, str] = {}  # assignment -> the revision checked here, so an edit made after that isn't locked


def _accept(keys: list[str]) -> bool:
    pins = [f"--expect={k}={_PINS[k]}" for k in keys if k in _PINS]
    return _script("assignments.py", "accept", *keys, *pins)


def _behind(keys: list[str]) -> list[str]:
    import assignments

    return assignments.behind(keys)


def _changed() -> set[str]:
    import assignments

    return set(assignments.changes())


def _state() -> dict[str, dict]:
    """Every assignment's revision and the hashed pieces it's made of."""
    import assignments

    return assignments.current()


def _stale_manifests(skills: list[str]) -> list[str]:
    import skill_manifest

    return [s for s in skills if (config_path(s).parent / skill_manifest.NAME).is_file() and skill_manifest.problems([s])]


# ── Which assignments this change touched ─────────────────────────────────────

def affected(state: dict[str, dict], mine: list[str]) -> dict[str, set[str]]:
    """assignment -> the pieces this change may move: the reinstalled copies, and any assignment on the same
    agent whose fingerprint includes one of them as a step, directly or through another step."""
    out: dict[str, set[str]] = {key: {"installed"} for key in mine}
    grew = True
    while grew:
        grew = False
        for key, row in state.items():
            agent = key.split("/", 1)[0]
            for part in row["parts"]:
                step = f"{agent}/{part.removeprefix('step:')}"
                if part.startswith("step:") and step in out and part not in out.get(key, ()):
                    out.setdefault(key, set()).add(part)
                    grew = True
    return out


def _folder(folder: Path) -> dict[str, bytes]:
    from app import fingerprint

    return {p.relative_to(folder).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
            for p in fingerprint._files(folder)} if folder.is_dir() else {}


def _only_rezoned(old: bytes | None, new: bytes) -> bool:
    """skill.yaml differs only in the hashes of config.json."""
    def rest(raw):
        data = yaml.safe_load(raw.decode("utf-8")) if raw else None
        if not isinstance(data, dict) or not isinstance(data.get("resources"), dict):
            return None
        data.pop("version", None)
        data["resources"].pop("config.json", None)
        return data

    try:
        return old is not None and rest(old) is not None and rest(old) == rest(new)
    except (yaml.YAMLError, UnicodeDecodeError):
        return False


def _stray_files(was: dict[str, bytes], now: dict[str, bytes], config_text: str) -> list[str]:
    import skill_manifest

    want = config_text.encode("utf-8").replace(b"\r\n", b"\n")
    stray = []
    for name in sorted(set(was) | set(now)):
        if name == "config.json":
            if now.get(name) != want:
                stray.append(name)
        elif was.get(name) != now.get(name) and not (
                name == skill_manifest.NAME and name in now and _only_rezoned(was.get(name), now[name])):
            stray.append(name)
    return stray


def attribute(before: dict[str, dict], after: dict[str, dict], scope: dict[str, set[str]],
              new: set[str]) -> tuple[list[str], list[str]]:
    """(assignments to accept, unrelated ones to leave pending). Refuses when an affected assignment changed
    in a way this operation can't explain."""
    unclear = []
    for key, allowed in sorted(scope.items()):
        if key not in before or key not in after:
            unclear.append(f"{key} (added or removed)")
            continue
        a, b = before[key]["parts"], after[key]["parts"]
        moved = {p for p in set(a) | set(b) if a.get(p) != b.get(p)}
        if other := sorted(moved - allowed):
            unclear.append(f"{key} ({', '.join(other)})")
        elif key in new and not moved:
            unclear.append(f"{key} (no matching change)")
    if unclear:
        raise Refused(f"Can't tell that only the time zone changed in {'; '.join(unclear)}. "
                      "Something else was edited while this ran. Review it with `python scripts/assignments.py`.")
    return sorted(new & set(scope)), sorted(new - set(scope))


def apply(agents: dict[str, Agent], files: dict[Path, str], rezoned: list[str]) -> list[str]:
    """Write, reinstall and accept. Returns the accepted assignments; on any failure everything goes back."""
    holders = [(skill, a.name) for skill in rezoned for a in agents.values() if skill in a.installed_skills()]
    mine = [f"{a}/{s}" for s, a in holders]
    state = _state() if holders else {}
    scope = affected(state, mine)
    before = _changed() if holders else set()
    if pending := sorted(before & set(scope)):
        raise Refused(f"These already have unaccepted changes: {', '.join(pending)}. "
                      "Review them with `python scripts/assignments.py` first.")
    if stale := _behind(mine) if mine else []:
        raise Refused(f"The installed copy differs from Skills/ for {', '.join(stale)}. "
                      "Reinstall and accept those first, so only the time zone changes here.")
    if holders and (config.REPO_ROOT / config.AGENTS_DIR).resolve() != (REPO / "agents").resolve():
        raise Refused("install_skill.py only installs into agents/. Unset AGENTS_DIR to change a report's time zone.")
    if holders and (stale := _stale_manifests(rezoned)):
        raise Refused(f"skill.yaml is out of date for {', '.join(stale)}. Refresh it with "
                      "`python scripts/skill_manifest.py`, reinstall and accept first.")
    saved = {path: _read(path) for path in files}
    copies = {f"{a}/{s}": (agents[a].skills_dir / s, config_path(s)) for s, a in holders}
    originals = {key: _folder(folder) for key, (folder, _) in copies.items()}
    for skill in rezoned:
        manifest = config_path(skill).parent / "skill.yaml"
        if manifest.is_file():
            saved[manifest] = _read(manifest)
    done: list[tuple[str, str]] = []
    try:
        for path, text in files.items():
            _write(path, text)
        for skill, agent in holders:
            done.append((skill, agent))
            if not _install(skill, agent):
                raise Refused(f"Couldn't reinstall {skill} on {agent}.")
        if not holders:
            return []
        after = _state()
        for key, (folder, source) in copies.items():
            stray = sorted({f for where in (source.parent, folder)
                            for f in _stray_files(originals[key], _folder(where), files[source])})
            if stray:
                raise Refused(f"Can't tell that only the time zone changed in {key}: {', '.join(stray)} "
                              "changed some other way while this ran.")
        keys, unrelated = attribute(state, after, scope, _changed() - before)
        _PINS.update({k: after[k]["revision"] for k in keys})
        try:
            if keys and not _accept(keys):
                raise Refused(f"The tests for {', '.join(keys)} didn't pass, or something changed before they ran.")
        finally:
            _PINS.clear()
        if unrelated:
            print(f"Left pending, because this change didn't touch them: {', '.join(unrelated)}. "
                  "Review them with `python scripts/assignments.py`.")
        return keys
    except BaseException:
        for path, text in saved.items():
            if path in files and path.is_file() and _read(path) not in (files[path], text):
                print(f"Left {path} as it is now: someone else edited it while this ran.", file=sys.stderr)
                continue
            _write(path, text)
        for skill, agent in done:
            _install(skill, agent)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timezone", default="", help="a name like America/Chicago")
    parser.add_argument("--daily", action="store_true", help="every schedule that runs seven days a week")
    parser.add_argument("--other", action="store_true", help="every weekly or part-week schedule")
    parser.add_argument("--only", action="append", default=[], metavar="AGENT/SCHEDULE")
    parser.add_argument("--at", action="append", default=[], metavar="AGENT/SCHEDULE=HH:MM")
    parser.add_argument("--dry-run", action="store_true", help="show what would change and write nothing")
    args = parser.parse_args(argv)

    agents = load_agents()
    found = entries(agents)
    if not (args.timezone or args.at or args.daily or args.other or args.only):
        print(listing(found))
        return 0
    try:
        changes = plan(found, zone=args.timezone, daily=args.daily, other=args.other, only=args.only, at=args.at)
        files, rezoned = files_for(found, changes)
        if not files:
            print("Already set that way. Nothing changed.")
            return 0
        for key, fields in changes.items():
            print(f"{key}: " + ", ".join(f"{k} {v}" for k, v in fields.items()))
        for skill in rezoned:
            print(f"{skill}: config.json time zone {args.timezone}")
        if args.dry_run:
            print("Dry run. Nothing written.")
            return 0
        accepted = apply(agents, files, rezoned)
    except Refused as exc:
        print(f"Nothing changed. {exc}", file=sys.stderr)
        return 1
    if accepted:
        print(f"Reinstalled and accepted: {', '.join(accepted)}")
    print(listing(entries(load_agents())))
    print(RESTART)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
