"""Which packages each part of the team needs, and whether they really load here.

"Installed" isn't enough: Windows can block one file inside a package that pip installed fine, and
the import fails later. scripts/verify_setup.py reports this list; the Discord gateway uses it to
keep text chat running when voice can't load.

Standard library only, so it works before anything is installed. Each name is import → pip package.
"""
from __future__ import annotations

import importlib
import sys
import types

# requirements.txt: the team on your computer.
LOCAL = {
    "yaml": "pyyaml",
    "httpx": "httpx",
    "dotenv": "python-dotenv",
    "tzdata": "tzdata",
    "openpyxl": "openpyxl",
    "fpdf": "fpdf2",
    "discord": "discord.py",
    "slack_sdk": "slack_sdk",
}
# Also in requirements.txt. Chat doesn't use them; the cloud health page and scripts/check.py do.
WEB = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "opentelemetry.trace": "opentelemetry-api",
}
# requirements-voice.txt: talking out loud in Discord. Optional everywhere.
VOICE = {
    "audioop": "audioop-lts",
    "nacl.secret": "PyNaCl",
    "davey": "davey",
    "websockets": "websockets",
    "discord.ext.voice_recv": "discord-ext-voice-recv",
}
# requirements-cloud.txt: the shared task list. Fly installs it; your computer doesn't need it.
CLOUD = {
    "psycopg": "psycopg",
    "psycopg_pool": "psycopg-pool",
}


def explain(exc: BaseException) -> str:
    """Why an import failed, in plain words."""
    text = str(exc).lower()
    if "application control" in text or "wdac" in text:
        return "is installed, but Windows blocked one of its files"
    if isinstance(exc, ModuleNotFoundError):
        return "isn't installed"
    if any(sign in text for sign in ("dll load failed", "shared object", "dlopen", "architecture", "symbol not found")):
        return "is installed, but one of its files won't load on this computer"
    return f"is installed, but doesn't load ({type(exc).__name__})"


# What failed when prepare_discord() tried it. Later imports only see "missing", so keep the real reason.
_failed: dict[str, str] = {}


def reason(exc: BaseException, module: str = "") -> str:
    """explain(), naming the package that's missing when it isn't `module` itself."""
    missing = (getattr(exc, "name", "") or "").split(".")[0] if isinstance(exc, ModuleNotFoundError) else ""
    return f"needs {missing}, which isn't installed" if missing and missing != module.split(".")[0] else explain(exc)


def problem(module: str) -> str:
    """"" when the module loads, else why not. Really imports it."""
    if module in _failed:
        return _failed[module]
    try:
        importlib.import_module(module)
    except Exception as exc:  # noqa: BLE001 - a broken file can raise OSError or RuntimeError, not only ImportError
        return reason(exc, module)
    return ""


def prepare_discord() -> None:
    """Let discord.py load for text chat even when a voice file can't. Call before `import discord`.

    discord.py imports all three of these at startup. It copes when DAVE or PyNaCl is missing, but not
    when one is there and broken, so a broken one is marked missing. It needs audioop, but only to
    change the volume of a sound, so an empty stand-in takes its place. voice() then keeps voice off.
    A file that failed is never loaded, and an error in discord.py itself still shows.
    """
    for module in ("audioop", "davey", "nacl.secret"):
        if module not in _failed and (why := problem(module)):
            _failed[module] = why
            sys.modules[module] = types.ModuleType(module, "Stand-in: voice is off.") if module == "audioop" else None


def voice_problem() -> str:
    """"" when every voice package loads, else the first one that doesn't and why."""
    prepare_discord()
    for module, package in VOICE.items():
        if why := problem(module):
            return f"{package} {why}"
    return ""


def voice() -> tuple[types.ModuleType | None, str]:
    """(app.discord_audio, "") when Discord voice can run here, else (None, why)."""
    if why := voice_problem():
        return None, why
    try:
        from . import discord_audio
    except Exception as exc:  # noqa: BLE001 - voice must never take text chat down
        return None, f"the voice code {reason(exc, 'app')}"
    return discord_audio, ""
