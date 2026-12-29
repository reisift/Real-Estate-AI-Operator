from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_env(root: Path) -> str:
    """Load .env. Returns what went wrong, because without it every key just looks missing."""
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        if (root / ".env").is_file():
            return ".env was not read: python-dotenv doesn't load. Run: python scripts/verify_setup.py"
    except Exception as exc:  # noqa: BLE001 - never print the file's contents
        return f".env was not read ({type(exc).__name__}). Save it as plain UTF-8 text and start again."
    return ""


ENV_PROBLEM = _read_env(REPO_ROOT)
if ENV_PROBLEM:
    print(f"[setup] {ENV_PROBLEM}", flush=True)

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
# Skill-level models (reference/models.md). Anthropic stays the default and fallback.
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
# Output headroom for reasoning models, on top of CHAT_MAX_TOKENS for the reply.
OPENROUTER_REASONING_TOKENS = max(0, int(os.environ.get("OPENROUTER_REASONING_TOKENS", "1500")))
# Tool results carry owner names, addresses and call notes. An old secret must not opt out.
OPENROUTER_DATA_COLLECTION = "deny"
DATABASE_URL = os.environ.get("DATABASE_URL", "")
_memory_bus = os.environ.get("MEMORY_BUS", "").strip().lower()
MEMORY_BUS = _memory_bus in ("1", "true", "yes")
# In the cloud, web, worker and chat are separate processes, so a list in memory would be a private
# one in each. MEMORY_BUS=0 says a database is required (the Dockerfile sets it, whoever hosts the
# image), and so does running on a Fly machine. app/bus.py then refuses to fall back to memory.
DATABASE_REQUIRED = _memory_bus in ("0", "false", "no") or bool(
    os.environ.get("FLY_MACHINE_ID") or os.environ.get("FLY_PROCESS_GROUP")
)

# Where the team talks: "discord" or "slack". Rooms for both: channels.yaml.
CHAT_PLATFORM = os.environ.get("CHAT_PLATFORM", "discord").strip().lower() or "discord"

AGENTS_DIR = os.environ.get("AGENTS_DIR", "agents")


def _agent_folders() -> tuple[str, ...]:
    base = REPO_ROOT / AGENTS_DIR
    return tuple(sorted(p.name for p in base.iterdir() if (p / "agent.yaml").is_file())) if base.is_dir() else ()


# Discord: one bot (application) per employee, token DISCORD_BOT_TOKEN_<FOLDER NAME>.
DISCORD_AGENTS = _agent_folders()
DISCORD_BOT_TOKENS = {
    name: os.environ.get(f"DISCORD_BOT_TOKEN_{name.upper()}", "").strip()
    for name in DISCORD_AGENTS
}

# Slack: one app for the whole team (Socket Mode). It posts under each agent's name and icon.
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "").strip()  # xoxb-...
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "").strip()  # xapp-... (connections:write)

# Delay for grouping related text fragments. A repeated question never restarts it.
CHAT_DEBOUNCE_SECONDS = float(os.environ.get("CHAT_DEBOUNCE_SECONDS") or os.environ.get("DISCORD_DEBOUNCE_SECONDS") or "4")
# Delivered turns per operator and channel/thread, in addition to open assignments.
CHAT_HISTORY_MESSAGES = int(os.environ.get("CHAT_HISTORY_MESSAGES") or os.environ.get("DISCORD_HISTORY_MESSAGES") or "20")


WORKER_POLL_SECONDS = float(os.environ.get("WORKER_POLL_SECONDS", "2"))
# Team-wide pin. An old AGENT_MODEL secret must not override the agent or skill fallback.
AGENT_MODEL = "claude-sonnet-5-5"
MAX_HOPS = int(os.environ.get("MAX_HOPS", "10"))
CHAT_MAX_TOKENS = int(os.environ.get("CHAT_MAX_TOKENS", "1200"))
# Tool calls allowed per operator message (agents with skills only).
CHAT_MAX_TOOL_ROUNDS = int(os.environ.get("CHAT_MAX_TOOL_ROUNDS", "4"))
# Actual assignment planning, signed tool requests and calculation reviews are
# independent of the short spoken answer. Bounds also cover all resumptions.
WORK_MAX_TOKENS = max(2048, int(os.environ.get("WORK_MAX_TOKENS", "4096")))
WORK_MAX_TOOL_ROUNDS = min(20, max(5, int(os.environ.get("WORK_MAX_TOOL_ROUNDS", "10"))))


def model_spec(value: str | None = None) -> str:
    """Resolve a live route. All Claude aliases use direct Sonnet; skill primaries may use OpenRouter.

    Never apply this to historical prices or ledger rows. Leave invalid specs for llm.parse_spec.
    """
    spec = (value or "").strip()
    name = spec.lower().removeprefix("openrouter:").strip().lstrip("~")
    if not spec or name.startswith(("claude-", "anthropic/claude-", "anthropic:claude-")):
        return f"anthropic:{AGENT_MODEL}"
    return spec
