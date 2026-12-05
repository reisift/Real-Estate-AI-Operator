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
DATABASE_URL = os.environ.get("DATABASE_URL", "")
MEMORY_BUS = os.environ.get("MEMORY_BUS", "0").lower() in ("1", "true", "yes")

# One Discord application per employee.
DISCORD_AGENTS = ("atlas", "diggs", "roma", "quinn", "candyman")
DISCORD_BOT_TOKENS = {
    name: os.environ.get(f"DISCORD_BOT_TOKEN_{name.upper()}", "").strip()
    for name in DISCORD_AGENTS
}
DISCORD_AI_TEAM_CHANNEL = os.environ.get("DISCORD_AI_TEAM_CHANNEL", "ai-team")
DISCORD_GENERAL_CHANNEL = os.environ.get("DISCORD_GENERAL_CHANNEL", "general")
# Quiet period after the operator's last message. A new message restarts it.
DISCORD_DEBOUNCE_SECONDS = float(os.environ.get("DISCORD_DEBOUNCE_SECONDS", "4"))
# Earlier channel messages an agent sees as conversation context.
DISCORD_HISTORY_MESSAGES = int(os.environ.get("DISCORD_HISTORY_MESSAGES", "20"))

AGENTS_DIR = os.environ.get("AGENTS_DIR", "agents")
WORKER_POLL_SECONDS = float(os.environ.get("WORKER_POLL_SECONDS", "2"))
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-sonnet-4-6")
MAX_HOPS = int(os.environ.get("MAX_HOPS", "10"))
CHAT_MAX_TOKENS = int(os.environ.get("CHAT_MAX_TOKENS", "1200"))
# Tool calls allowed per operator message (agents with skills only).
CHAT_MAX_TOOL_ROUNDS = int(os.environ.get("CHAT_MAX_TOOL_ROUNDS", "4"))
