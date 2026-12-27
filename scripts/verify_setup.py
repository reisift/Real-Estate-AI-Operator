"""Is this computer ready? Loads every package for real, because "installed" doesn't mean it works.

    python scripts/verify_setup.py            are the packages installed and working here?
    python scripts/verify_setup.py --launch   after .env is filled in: will `python -m app.gateway` run the whole team here?
    python scripts/verify_setup.py --voice    also require the optional Discord voice add-on
    python scripts/verify_setup.py --cloud    also check what the cloud step needs from this computer
    python scripts/verify_setup.py --image    used by the Dockerfile: the packages Fly runs on

Changes nothing, connects to nothing, and never prints a key or a setting's value. Exit 0 when what
you asked about is ready. A part you didn't ask about is still reported, never hidden.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import database_url, packages  # noqa: E402  (standard library only)

OLDEST, NEWEST = (3, 12), (3, 15)  # .github/workflows/setup.yml installs on each of these
HELP = "guides/TROUBLESHOOTING.md → Installing"
RESULT = "VERIFY_RESULT "


def line(ok: bool, text: str) -> bool:
    print(f"  {'ok     ' if ok else 'PROBLEM'} {text}")
    return ok


def load(group: dict[str, str]) -> dict[str, str]:
    """Package → why it doesn't load. Empty when they all do."""
    return {package: why for module, package in group.items() if (why := packages.problem(module))}


def show(group: dict[str, str], broken: dict[str, str]) -> None:
    for package, why in broken.items():
        line(False, f"{package} {why}")
    if good := [p for p in group.values() if p not in broken]:
        line(True, "loads: " + ", ".join(good))


def python_ok() -> bool:
    version = sys.version_info[:2]
    span = f"{OLDEST[0]}.{OLDEST[1]} to {NEWEST[0]}.{NEWEST[1]}"
    here = f"Python {platform.python_version()}, {platform.system()} {platform.machine()}"
    if version < OLDEST:
        return line(False, f"{here}. The team needs Python {span}: https://www.python.org/downloads/")
    line(True, here)
    if version > NEWEST:
        print(f"  note    Newer than we've tested ({span}). If a package won't load, use one of those.")
    return True


def wrong_python() -> str:
    """The command to use when this isn't the project's own Python."""
    if sys.prefix != sys.base_prefix:
        return ""
    for name in (".venv", "venv"):
        for tail in ("Scripts/python.exe", "bin/python"):
            if (REPO / name / tail).exists():
                return str(Path(name) / tail)
    return ""


def start_probe() -> dict:
    """Import what the team imports when it starts, and read the employee list."""
    for module in ("dispatcher", "discord_gateway", "gateway", "hello", "slack_gateway"):
        importlib.import_module(f"app.{module}")
    from app import config
    from app.registry import load_agents

    return {"employees": [agent.label for agent in load_agents().values()], "moved": config.AGENTS_DIR != "agents"}


def voice_probe() -> dict:
    """The same voice start-up the Discord gateway runs, up to connecting."""
    from app import discord_gateway

    discord_gateway._prepare_voice()
    return {"voice_off": discord_gateway.VOICE_OFF}


def launch_probe() -> dict:
    """With the real .env: would `python -m app.gateway` run the whole team here? Nothing connects.

    With the to-do list in memory, that command also does the work. With a database it only listens, and
    the work needs `python -m app.dispatcher` next to it (app/gateway.py main).
    """
    from app import bus, config, gateway

    wrong = [config.ENV_PROBLEM] if config.ENV_PROBLEM else []
    memory, database = bus._use_memory(), ""
    if not memory:
        try:
            bus._dsn()
            bus._driver("psycopg_pool")
        except bus.StorageUnavailable as exc:
            database = str(exc)
    if config.CHAT_PLATFORM not in ("discord", "slack"):
        wrong.append("CHAT_PLATFORM must be discord or slack")
    elif missing := gateway._platform().ready():
        wrong.append(missing)
    return {**start_probe(), "wrong": wrong, "memory": memory, "database": database}


PROBES = {"start": start_probe, "voice": voice_probe, "launch": launch_probe}


def run_probe(name: str) -> None:
    """In the child process. A failure is reported by type, place and setting name. Never by its message,
    which can quote a setting's value."""
    try:
        found = PROBES[name]()
    except BaseException as exc:  # noqa: BLE001 - including SystemExit
        place, settings = "", []
        for frame in traceback.extract_tb(exc.__traceback__):
            path = Path(frame.filename)
            if not path.is_relative_to(REPO) or path.relative_to(REPO).parts[0] not in ("app", "clients"):
                continue
            place = f"{path.relative_to(REPO).as_posix()} line {frame.lineno}"
            if isinstance(exc, ValueError):  # the names written in our own code, not anything typed in
                settings = re.findall(r'(?:environ\.get|getenv)\("([A-Z][A-Z0-9_]*)"', frame.line or "")
        why = packages.reason(exc, "app") if isinstance(exc, ImportError) else ""
        found = {"failed": {"type": type(exc).__name__, "place": place, "settings": settings, "import": why}}
    print(RESULT + json.dumps(found), flush=True)


def probe(name: str, **settings: str) -> dict:
    """Run one of PROBES in a fresh process. Only its result line is used; its other output is dropped."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **settings}
    if settings:  # a package check must not depend on this computer's cloud settings
        for key in ("DATABASE_URL", "FLY_MACHINE_ID", "FLY_PROCESS_GROUP"):
            env.pop(key, None)
    try:
        ran = subprocess.run([sys.executable, __file__, "--probe", name], cwd=REPO, env=env, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=180)
    except subprocess.TimeoutExpired:
        return {"failed": {"type": "it didn't finish in 3 minutes"}}
    found = [row for row in ran.stdout.splitlines() if row.startswith(RESULT)]
    return json.loads(found[-1].removeprefix(RESULT)) if found else {"failed": {"type": f"Python stopped, exit code {ran.returncode}"}}


def why_failed(failed: dict) -> str:
    if settings := failed.get("settings"):
        return f"{' or '.join(settings)} isn't a number the team can use. Fix that line in .env, or delete it to use the default"
    if why := failed.get("import"):
        return f"it {why}" if why.startswith("needs") else f"a package {why}"
    place = f" at {failed['place']}" if failed.get("place") else ""
    return f"{failed['type']}{place}. Show this line to your AI assistant"


def roster_ok(found: dict) -> bool:
    if failed := found.get("failed"):
        return line(False, f"the team's code doesn't start: {why_failed(failed)}")
    if not found["employees"]:
        fix = "the folder AGENTS_DIR names. Fix that setting, or delete it" if found["moved"] else "the agents folder. Get that folder back"
        return line(False, f"no employees found. There's no <name>/agent.yaml in {fix}")
    return line(True, "the team's code starts: " + ", ".join(found["employees"]))


def local() -> bool:
    print("LOCAL: run the team on this computer (text chat, all employees)")
    ready = python_ok()
    if not ready:
        return False
    packages.prepare_discord()
    broken = load(packages.LOCAL)
    show(packages.LOCAL, broken)
    ready = not broken and roster_ok(probe("start", MEMORY_BUS="1", PYTHON_DOTENV_DISABLED="1"))
    if web := load(packages.WEB):
        show({}, web)
        print("          Chat works without that. scripts/check.py and the cloud need it.")
    if broken and (python := wrong_python()):
        print(f"  note    This ran outside the project's own Python. Use: {python} scripts/verify_setup.py")
    elif broken:
        print("  next    pip install -r requirements.txt, then run this again.")
    if any("Windows blocked" in why for why in broken.values()):
        print(f"  next    Leave Windows security on. See {HELP}.")
    return ready


def launch() -> bool:
    print("LAUNCH: your .env settings for this computer")
    found = probe("launch")
    if not roster_ok(found):
        return False
    for why in found["wrong"]:
        line(False, why)
    if not found["wrong"]:
        line(True, "chat has a token to connect with")
    if found["memory"]:
        line(True, "python -m app.gateway runs everything: chat, and the work the team picks up")
    else:
        line(False, "python -m app.gateway would only listen here, and nobody would do the work. Set MEMORY_BUS=1 in .env")
        print("  note    Using your own Postgres on this computer on purpose? Then it takes two terminals:")
        print("          python -m app.gateway and python -m app.dispatcher. This check doesn't cover that setup.")
        if found["database"]:
            print(f"          Fix this first: {found['database']}")
    return found["memory"] and not found["wrong"]


def voice() -> tuple[bool, bool]:
    """(ready, installed at all)"""
    print("VOICE: talk out loud in Discord (optional)")
    broken = load(packages.VOICE)
    # Some of these arrive with other packages, so the add-on itself is what counts as installed.
    absent = broken.get("discord-ext-voice-recv") == "isn't installed"
    if absent and all("isn't installed" in why for why in broken.values()):
        print("  off     Not installed. Text chat doesn't need it.")
        return False, False
    show(packages.VOICE, broken)
    if not broken:
        found = probe("voice", MEMORY_BUS="1", PYTHON_DOTENV_DISABLED="1")
        why = why_failed(found["failed"]) if "failed" in found else found["voice_off"]
        if line(not why, f"Discord voice doesn't start: {why}" if why else "Discord voice starts"):
            return True, True
    print("          Voice is off. Text chat works without it.")
    return False, True


def fly_ok() -> bool:
    command = shutil.which("fly") or shutil.which("flyctl")
    if not command:
        return line(False, "the fly command isn't installed (START_HERE.md → Tools)")
    try:
        ran = subprocess.run([command, "version"], capture_output=True, text=True, timeout=60)
    except OSError as exc:
        blocked = getattr(exc, "winerror", None) == 4551 or "application control" in str(exc).lower()
        return line(False, "the fly command is installed, but "
                    + (f"Windows blocked it. Leave Windows security on. See {HELP}" if blocked else "it won't start"))
    except subprocess.TimeoutExpired:
        return line(False, "the fly command didn't answer")
    return line(ran.returncode == 0, "the fly command runs" if ran.returncode == 0 else "the fly command doesn't run")


def database_ok(url: str) -> bool:
    """The shape of DATABASE_URL only. Fly checks the connection when it starts."""
    if not url:
        return line(False, "DATABASE_URL is empty in .env (cloud guide step 1)")
    if why := database_url.problem(url):
        return line(False, f"DATABASE_URL {why}")
    return line(True, "DATABASE_URL is a well-formed address")


def cloud() -> bool:
    from catalog_doctor import load_env

    print("CLOUD: what the cloud step needs from this computer")
    ready = fly_ok()
    try:
        name = tomllib.loads((REPO / "fly.toml").read_text(encoding="utf-8")).get("app", "")
    except (OSError, tomllib.TOMLDecodeError):
        name = ""
    named = bool(name) and name != "your-app-name"
    ready &= line(named, f"fly.toml names your app: {name}" if named else "fly.toml still needs your app name on line 1")
    ready &= database_ok(load_env(REPO / ".env").get("DATABASE_URL", ""))
    print("          Not checked here: the database itself. After you deploy, /health says whether it's connected.")
    return ready


def image() -> bool:
    print("CLOUD IMAGE: the packages Fly runs on")
    group = {**packages.WEB, **packages.CLOUD}
    broken = load(group)
    show(group, broken)
    return not broken


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--launch", action="store_true", help="check that one command can run the whole team here")
    parser.add_argument("--voice", action="store_true", help="fail when the voice add-on isn't ready")
    parser.add_argument("--cloud", action="store_true", help="check what deploying needs from this computer")
    parser.add_argument("--image", action="store_true", help="check the packages inside the Fly image")
    parser.add_argument("--probe", choices=PROBES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.probe:
        run_probe(args.probe)
        return 0

    installed = local()
    print()
    launch_ready = False
    if args.launch and installed:
        launch_ready = launch()
        print()
    voice_ready, voice_installed = voice() if sys.version_info[:2] >= OLDEST else (False, False)
    print()
    cloud_ready = True
    if args.image:
        cloud_ready = image()
        print()
    elif args.cloud:
        cloud_ready = cloud()
        print()

    print(f"Installed on this computer: {'YES' if installed else 'NO, fix the PROBLEM lines under LOCAL'}")
    if args.launch:
        print(f"Ready for local operation:  {'YES' if launch_ready else 'NO, fix the PROBLEM lines above'}")
    elif not args.image:
        print("Ready for local operation:  not checked. Once .env is filled in, add --launch")
    print("Voice (optional):           " + (
        "ready" if voice_ready else "installed, but not working. Text chat still works" if voice_installed
        else "not installed. Run: pip install -r requirements-voice.txt" if args.voice else "not installed, which is fine"))
    if args.cloud or args.image:
        print(f"Ready for the cloud:        {'YES' if cloud_ready else 'NO, fix the PROBLEM lines under CLOUD'}")
    else:
        print("Cloud:                      a later step. Nothing to do now")
    return 0 if installed and cloud_ready and (launch_ready or not args.launch) and (voice_ready or not args.voice) else 1


if __name__ == "__main__":
    raise SystemExit(main())
