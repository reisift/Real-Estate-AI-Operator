"""Which keys are filled in, by name only. Never prints a value.

    python scripts/catalog_doctor.py

Reads .env in the repo root. Exit 1 when a core key is missing.
Employees come from the folder the team runs from: AGENTS_DIR in the environment, else in .env, else agents/.
This is about keys only. Whether the packages load is python scripts/verify_setup.py.
App keys are reported and do not fail the check. Those apps are not wired yet.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

CORE = ["ANTHROPIC_API_KEY", "DATASIFT_API_KEY"]


def load_env(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    if not path.is_file():
        return found
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        found[key.strip()] = value.strip().strip('"').strip("'")
    return found


def _dotenv(path: Path) -> dict[str, str]:
    """The same reading app/config.py gets, when python-dotenv is installed. Nothing is put in os.environ."""
    if not path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
    except ImportError:
        return load_env(path)
    try:
        return {k: v for k, v in dotenv_values(path).items() if v is not None}
    except Exception:  # noqa: BLE001 - never print the file's contents
        return {}


def agents_dir() -> Path:
    """The folder app/config.py loads the team from. The environment wins over .env, as load_dotenv() has it."""
    where = os.environ.get("AGENTS_DIR")
    if where is None:
        where = _dotenv(REPO / ".env").get("AGENTS_DIR", "agents")
    return REPO / where


def team() -> list[str]:
    """Every employee on the active team, so a new hire's keys are checked too."""
    base = agents_dir()
    try:
        return sorted(p.name.upper() for p in base.iterdir() if (p / "agent.yaml").is_file()) if base.is_dir() else []
    except (OSError, ValueError):
        return []


DISCORD = [f"DISCORD_BOT_TOKEN_{name}" for name in team()]
SLACK = ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"]
VOICE = ["ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"]
VOICE_OWN = [f"ELEVENLABS_VOICE_ID_{name}" for name in team()]
SKILL_OPTIONAL = [
    "OPENROUTER_API_KEY",
    "GOOGLE_PERSONAL_CLIENT_ID",
    "GOOGLE_PERSONAL_CLIENT_SECRET",
    "GOOGLE_PERSONAL_REFRESH_TOKEN",
    "OPENWEBNINJA_API_KEY",
    "TRESTLE_API_KEY",
    "SMARTSKIP_KEY",
    "DIRECTSKIP_API_KEY",
    "SMARTSKIP_EMAIL",
    "SMARTSKIP_PASSWORD",
    "TRACERFY_API_KEY",
    "ENFORMION_AP_NAME",
    "ENFORMION_AP_PASSWORD",
    "SERPAPI_KEY",
    "SERPER_API_KEY",
]
APP_OPTIONAL = [
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "FIRECRAWL_API_KEY",
    "SCRAPFLY_KEY",
    "CAPTCHA_API_KEY",
]


def filled(env: dict[str, str], key: str) -> bool:
    return bool(env.get(key))


def report(title: str, env: dict[str, str], keys: list[str]) -> list[str]:
    missing = [key for key in keys if not filled(env, key)]
    print(title)
    for key in keys:
        print(f"  {'set    ' if filled(env, key) else 'missing'} {key}")
    return missing


def main() -> int:
    env = load_env(REPO / ".env")
    if not env:
        print("No .env yet. Copy .env.example to .env and fill the Core and Communication blocks.")
        return 1
    print("Names only. Values are not shown.")
    missing = report("Core", env, CORE)
    names = team()
    platform = (env.get("CHAT_PLATFORM") or "discord").lower()
    if platform == "slack":
        missing += report("Communication (Slack)", env, SLACK)
    else:
        missing += report("Communication (Discord)", env, [f"DISCORD_BOT_TOKEN_{n}" for n in names])
    if not names:
        print("  No employees found. Check the agents folder, or the AGENTS_DIR setting if you use one.")
        missing.append("AGENTS_DIR")
    report("Voice (optional, text chat works without it)", env, VOICE)
    for key in (f"ELEVENLABS_VOICE_ID_{n}" for n in names):
        state = "set    " if filled(env, key) else "default"
        print(f"  {state} {key}")
    report("Skills (optional, not required to boot)", env, SKILL_OPTIONAL)
    report("Apps (optional, not wired)", env, APP_OPTIONAL)
    if missing:
        print(f"{len(missing)} required name(s) empty. Fill those in .env.")
        return 1
    print("Required names are set. To check the packages load: python scripts/verify_setup.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
