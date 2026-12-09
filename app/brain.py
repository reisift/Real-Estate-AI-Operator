"""Operator brain: interview pages + DataSift course pack + durable learnings.

- `brain/*.md` — operator interview pages + core defaults (skipped while they still say Not filled in.)
  (`soul.md`, `anti-ai-style.md` ship filled; edit, don't blank them)
- `brain/datasift/` — shared DataSift course knowledge (always loaded)
- Learnings — `kv_state` key `brain:learned` (survives Fly); optional local `brain/learned.md`

Never invent company facts. Never store full phone numbers or one-off seller dossiers.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, privacy, state

PAGES = ("soul.md", "anti-ai-style.md", "user.md", "voice.md", "roles.md", "bio.md", "business.md")
PAGE_KEYS = ("soul", "user", "voice", "roles", "bio", "business", "learned")
LEARNED_KEY = "brain:learned"
LEARNED_FILE = "learned.md"
DATASIFT_DIR = "datasift"
MAX_LEARNED = 80
MAX_FACT_CHARS = 400
MAX_DATASIFT_CHARS = 48_000


def _root() -> Path:
    return config.REPO_ROOT / "brain"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _notes() -> list[dict[str, Any]]:
    raw = state.get(LEARNED_KEY)
    if isinstance(raw, list):
        return [n for n in raw if isinstance(n, dict)]
    return []


def _datasift_chunks() -> list[str]:
    folder = _root() / DATASIFT_DIR
    if not folder.is_dir():
        return []
    chunks: list[str] = []
    total = 0
    for path in sorted(folder.glob("*.md")):
        if path.name.upper() == "README.MD" or path.name == "README.md":
            continue
        text = _read(path)
        if not text:
            continue
        block = f"## datasift/{path.name}\n\n{text}"
        if total + len(block) > MAX_DATASIFT_CHARS:
            break
        chunks.append(block)
        total += len(block)
    return chunks


def render() -> str:
    """Markdown for the system prompt: operator pages + datasift/ + learnings."""
    chunks: list[str] = []
    for name in PAGES:
        text = _read(_root() / name)
        if not text or "Not filled in." in text:
            continue
        chunks.append(f"## {name}\n\n{text}")

    datasift = _datasift_chunks()
    if datasift:
        chunks.append("# DataSift (course brain)\n\n" + "\n\n".join(datasift))

    notes = _notes()
    if notes:
        lines = ["## Learned (from the team)", ""]
        for note in notes[-40:]:
            at = (note.get("at") or "")[:10]
            agent = note.get("agent") or "?"
            page = note.get("page") or "learned"
            fact = privacy.mask_text(str(note.get("fact") or "").strip())
            source = str(note.get("source") or "").strip()
            if not fact:
                continue
            tail = f" _(source: {source})_" if source else ""
            lines.append(f"- [{at}] ({agent} → {page}) {fact}{tail}")
        if len(lines) > 2:
            chunks.append("\n".join(lines))
    else:
        learned_file = _read(_root() / LEARNED_FILE)
        if learned_file and "Not filled in." not in learned_file:
            chunks.append(f"## {LEARNED_FILE}\n\n{learned_file}")

    return "\n\n".join(chunks)


def record(agent: str, page: str, fact: str, source: str = "") -> dict[str, Any]:
    """Append one durable fact. Returns a tool result dict."""
    page = (page or "learned").strip().lower()
    if page.endswith(".md"):
        page = page[:-3]
    if page not in PAGE_KEYS:
        return {"ok": False, "error": f"page must be one of: {', '.join(PAGE_KEYS)}"}

    fact = privacy.mask_text((fact or "").strip())
    if len(fact) < 8:
        return {"ok": False, "error": "fact is too short"}
    if len(fact) > MAX_FACT_CHARS:
        fact = fact[: MAX_FACT_CHARS - 1] + "…"
    source = privacy.mask_text((source or "").strip())[:120]
    agent = (agent or "?").strip().lower() or "?"

    note = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "agent": agent,
        "page": page,
        "fact": fact,
        "source": source,
    }
    notes = _notes()
    notes.append(note)
    state.put(LEARNED_KEY, notes[-MAX_LEARNED:])

    file_ok = _append_learned_file(note)
    return {
        "ok": True,
        "page": page,
        "fact": fact,
        "persisted": "kv_state",
        "local_file": file_ok,
        "note": "Saved for every agent on the next turn. Don't dump seller dossiers into brain.",
    }


def _append_learned_file(note: dict[str, Any]) -> bool:
    """Best-effort local append. Fly disks are ephemeral; kv_state is the real store."""
    path = _root() / LEARNED_FILE
    line = (
        f"- [{note['at'][:10]}] ({note['agent']} → {note['page']}) {note['fact']}"
        + (f" _(source: {note['source']})_" if note.get("source") else "")
        + "\n"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            path.write_text(
                "# Learned\n\n"
                "Facts the team wrote while working. Interview pages stay above; this file is append-only.\n\n",
                encoding="utf-8",
            )
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
        return True
    except OSError:
        return False


def update_tool(agent_name: str):
    """Builtin tool every agent gets — same shape as skills.Tool."""
    from .skills import Tool

    def run(args: dict) -> dict:
        return record(
            agent=agent_name,
            page=str(args.get("page") or "learned"),
            fact=str(args.get("fact") or ""),
            source=str(args.get("source") or ""),
        )

    return Tool(
        name="update_brain",
        skill="",
        schema={
            "name": "update_brain",
            "description": (
                "Save a durable fact about this operator or their company into the shared brain "
                "so every agent remembers it on later turns. Use after a skill run or when the "
                "operator states something lasting (buy box, markets, team roles, preferences, "
                "what never to do). Do NOT save one-off seller records, full phone numbers, or guesses. "
                "Do not rewrite brain/datasift/ from this tool — that pack is course content."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "page": {
                        "type": "string",
                        "enum": list(PAGE_KEYS),
                        "description": "Which brain area this belongs to. Use learned if unsure.",
                    },
                    "fact": {
                        "type": "string",
                        "description": "One short durable sentence. No full phone numbers.",
                    },
                    "source": {
                        "type": "string",
                        "description": "Where it came from, e.g. skill name or 'operator said'.",
                    },
                },
                "required": ["page", "fact"],
            },
        },
        run=run,
    )
