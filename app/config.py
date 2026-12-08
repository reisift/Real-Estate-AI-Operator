from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

REPO_ROOT = Path(__file__).resolve().parent.parent

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
# Skill-level models (reference/models.md). Anthropic stays the default and fallback.
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
# Thinking budget for OpenRouter reasoning models, on top of CHAT_MAX_TOKENS for the reply.
OPENROUTER_REASONING_TOKENS = int(os.environ.get("OPENROUTER_REASONING_TOKENS", "1500"))
# Skill calls go only to OpenRouter providers that don't store or train on prompts: tool results
# carry owner names, addresses and call notes. OPENROUTER_DATA_COLLECTION=allow opts out.
OPENROUTER_DATA_COLLECTION = (
    "allow" if os.environ.get("OPENROUTER_DATA_COLLECTION", "deny").strip().lower() == "allow" else "deny"
)
DATABASE_URL = os.environ.get("DATABASE_URL", "")
MEMORY_BUS = os.environ.get("MEMORY_BUS", "0").lower() in ("1", "true", "yes")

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

# Quiet period after the operator's last message. A new message restarts it.
CHAT_DEBOUNCE_SECONDS = float(os.environ.get("CHAT_DEBOUNCE_SECONDS") or os.environ.get("DISCORD_DEBOUNCE_SECONDS") or "4")
# Earlier channel messages an agent sees as conversation context.
CHAT_HISTORY_MESSAGES = int(os.environ.get("CHAT_HISTORY_MESSAGES") or os.environ.get("DISCORD_HISTORY_MESSAGES") or "20")

WORKER_POLL_SECONDS = float(os.environ.get("WORKER_POLL_SECONDS", "2"))
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-sonnet-4-6")
MAX_HOPS = int(os.environ.get("MAX_HOPS", "10"))
CHAT_MAX_TOKENS = int(os.environ.get("CHAT_MAX_TOKENS", "1200"))
# Tool calls allowed per operator message (agents with skills only).
CHAT_MAX_TOOL_ROUNDS = int(os.environ.get("CHAT_MAX_TOOL_ROUNDS", "4"))
