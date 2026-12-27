"""Which keys are filled in, by name only. Never prints a value.

    python scripts/catalog_doctor.py

Reads .env in the repo root. Exit 1 when a core key is missing.
This is about keys only. Whether the packages load is python scripts/verify_setup.py.
App keys are reported and do not fail the check. Those apps are not wired yet.
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

CORE = ["ANTHROPIC_API_KEY", "DATASIFT_API_KEY"]
DISCORD = [
    "DISCORD_BOT_TOKEN_ATLAS",
    "DISCORD_BOT_TOKEN_DIGGS",
    "DISCORD_BOT_TOKEN_REED",
    "DISCORD_BOT_TOKEN_ROMA",
    "DISCORD_BOT_TOKEN_QUINN",
]
SLACK = ["SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"]
VOICE = ["ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"]
VOICE_OWN = [
    "ELEVENLABS_VOICE_ID_ATLAS",
    "ELEVENLABS_VOICE_ID_DIGGS",
    "ELEVENLABS_VOICE_ID_REED",
    "ELEVENLABS_VOICE_ID_ROMA",
    "ELEVENLABS_VOICE_ID_QUINN",
]
SKILL_OPTIONAL = [
    "OPENROUTER_API_KEY",
    "REISIFT_API_KEY",
    "GOOGLE_PERSONAL_CLIENT_ID",
    "GOOGLE_PERSONAL_CLIENT_SECRET",
    "GOOGLE_PERSONAL_REFRESH_TOKEN",
    "OPENWEBNINJA_API_KEY",
    "TRESTLE_API_KEY",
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
    platform = (env.get("CHAT_PLATFORM") or "discord").lower()
    if platform == "slack":
        missing += report("Communication (Slack)", env, SLACK)
    else:
        missing += report("Communication (Discord)", env, DISCORD)
    if filled(env, "REISIFT_API_KEY") and not filled(env, "DATASIFT_API_KEY"):
        print(
            "  note    REISIFT_API_KEY is set and DATASIFT_API_KEY is not. "
            "Class skills read DATASIFT_API_KEY. Put the same key in both."
        )
    report("Voice (optional, text chat works without it)", env, VOICE)
    for key in VOICE_OWN:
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
