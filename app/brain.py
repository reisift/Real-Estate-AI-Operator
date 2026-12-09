"""Operator brain: a linked vault under brain/, plus durable learnings.

Nothing in this folder is private. Every agent, in every channel, gets the whole tree.
`index.md` is the map. Pages point at each other with [[wikilinks]]. An empty interview
page is not a fact and does not override the page it links to.

`open_for` pulls the pages whose `see_when` phrases match the operator's message, so the
linked page sits next to the question instead of hoping a scan of the whole vault finds it.

Learnings — `kv_state` key `brain:learned` (survives Fly); optional local `brain/learned.md`.

Never invent company facts. Never store full phone numbers or one-off seller dossiers.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, privacy, state

PAGES = ("soul.md", "anti-ai-style.md", "user.md", "voice.md", "roles.md", "bio.md", "business.md")
PAGE_KEYS = ("soul", "user", "voice", "roles", "bio", "business", "learned")
LEARNED_KEY = "brain:learned"
LEARNED_FILE = "learned.md"
MAX_LEARNED = 80
MAX_FACT_CHARS = 400
_FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
_LINK = re.compile(r"\[\[([^\]|#]+)")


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


def _all_pages() -> list[tuple[str, str]]:
    """Every markdown file under brain/. index.md first, then the rest. Nothing dropped."""
    root = _root()
    if not root.is_dir():
        return []
    pages: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*.md")):
        text = _read(path)
        if not text:
            continue
        pages.append((path.relative_to(root).as_posix(), text))
    pages.sort(key=lambda item: (item[0] != "index.md", item[0]))
    return pages


def _frontmatter(text: str) -> dict[str, Any]:
    match = _FRONT.match(text)
    if not match:
        return {}
    data: dict[str, Any] = {}
    key: str | None = None
    for line in match.group(1).splitlines():
        if line.startswith("  - ") and key:
            bucket = data.get(key)
            if not isinstance(bucket, list):
                bucket = []
                data[key] = bucket
            bucket.append(line[4:].strip())
            continue
        if ":" in line and not line.startswith(" "):
            name, value = line.split(":", 1)
            key = name.strip()
            data[key] = value.strip()
    return data


def _resolve(target: str) -> Path | None:
    """[[datasift/people]] -> brain/datasift/people.md. Case-insensitive on the filename."""
    root = _root()
    rel = target.strip().replace("\\", "/")
    if rel.endswith(".md"):
        rel = rel[:-3]
    direct = root / f"{rel}.md"
    if direct.is_file():
        return direct
    want = f"{rel}.md".lower()
    if root.is_dir():
        for path in root.rglob("*.md"):
            if path.relative_to(root).as_posix().lower() == want:
                return path
    return None


def broken_links() -> list[str]:
    """Wikilinks that do not point at a page. Empty means the vault is connected."""
    missing: list[str] = []
    for rel, text in _all_pages():
        for target in _LINK.findall(text):
            if _resolve(target) is None:
                missing.append(f"{rel} -> [[{target.strip()}]]")
    return missing


def open_for(text: str, limit: int = 4) -> list[tuple[str, str]]:
    """Pages the map would open for this message, via each page's see_when phrases."""
    question = (text or "").lower()
    if not question.strip():
        return []
    hits: list[tuple[str, str]] = []
    for rel, body in _all_pages():
        raw = _frontmatter(body).get("see_when") or []
        phrases = raw if isinstance(raw, list) else [str(raw)]
        for phrase in phrases:
            needle = str(phrase).strip().lower()
            if len(needle) < 2:
                continue
            if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", question):
                hits.append((rel, body))
                break
        if len(hits) >= limit:
            break
    return hits


def opened_note(text: str) -> str:
    """The linked pages for this message, ready to sit next to the question."""
    pages = open_for(text)
    if not pages:
        return ""
    chunks = [
        "Opened from the brain for this message. index.md is the map, and these are the pages "
        "it points at. Answer from them. An earlier reply in this channel does not override a page."
    ]
    for rel, body in pages:
        chunks.append(f"## {rel}\n\n{body}")
    return "\n\n".join(chunks)


def render() -> str:
    """The entire brain folder, index first, then learnings. No page is withheld."""
    chunks = [f"## {rel}\n\n{text}" for rel, text in _all_pages()]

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


def _page_text(path: str) -> tuple[str, bool]:
    rel = (path or "").strip().replace("\\", "/")
    if rel.startswith("brain/"):
        rel = rel[len("brain/") :]
    target = rel[:-3] if rel.endswith(".md") else rel
    found = _resolve(target)
    if found is None:
        names = ", ".join(name for name, _ in _all_pages())
        return f"No page at {path}. Pages: {names}", True
    return _read(found), False


def navigation_tools():
    """Open the vault the way a linked brain is used: list, then read the page the map names."""
    from .skills import Tool

    def list_pages(_args: dict) -> dict:
        return {"ok": True, "pages": [rel for rel, _ in _all_pages()]}

    def read_page(args: dict) -> dict:
        text, missing = _page_text(str(args.get("path") or ""))
        if missing:
            return {"ok": False, "error": text}
        return {"ok": True, "path": str(args.get("path") or ""), "text": text}

    return [
        Tool(
            name="brain_list",
            skill="",
            schema={
                "name": "brain_list",
                "description": (
                    "List every page in the shared brain. Start at index.md, then open the page it links."
                ),
                "input_schema": {"type": "object", "properties": {}},
            },
            run=list_pages,
        ),
        Tool(
            name="brain_read",
            skill="",
            schema={
                "name": "brain_read",
                "description": (
                    "Open one brain page by its path, such as datasift/people.md or index.md. "
                    "Use it for who someone is, a DataSift feature, a course, or a definition. "
                    "Answer from the page, not from an earlier message and not from your CLAUDE.md."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Page path relative to brain/, with or without .md.",
                        }
                    },
                    "required": ["path"],
                },
            },
            run=read_page,
        ),
    ]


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
