"""Operator brain: a linked vault under brain/, plus durable learnings.

Nothing in this folder is private. Every agent, in every channel, can open all of it.

Two shelves. The core (brain/*.md, brain/datasift/*.md, and the index.md of each folder in
brain/datasift/) is in every prompt. The library (everything deeper: feature pages, help
articles, case studies) is opened when it is needed, because sending it with every message
would cost more than the rest of the conversation.

`index.md` is the map. Pages point at each other with [[wikilinks]]. An empty interview
page is not a fact and does not override the page it links to.

`open_for` pulls the pages whose `see_when` phrases match the operator's message, so the
linked page sits next to the question. `search` finds a library page from any words.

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
OPEN_PAGES = 4
OPEN_CHARS = 24_000
_HOW_TO = re.compile(r"(?i)\b(how (do|to|can|would|should)|where (do|is|are|can)|can (i|you|we))\b")
_STOP = frozenset(
    "a an and are as at be but by can did do does for from get has have how i if in into is it its "
    "me my not of on or our should so that the their them then there they this to up us was we what "
    "when where which who why will with you your make set look good thing datasift sift reisift use using".split()
)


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


def is_library(rel: str) -> bool:
    """A page that is opened when needed instead of being sent with every message."""
    parts = rel.split("/")
    if len(parts) <= 2:
        return False
    return not (len(parts) == 3 and parts[2] == "index.md")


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


def _is_article(rel: str) -> bool:
    return is_library(rel) and rel.startswith("datasift/features/") and not rel.endswith("/index.md")


def _title(rel: str, text: str) -> str:
    match = re.search(r"(?m)^#\s+(.+?)\s*$", text)
    return match.group(1) if match else rel


def _words(text: str) -> list[str]:
    """Search words: lowercase, no filler, plurals folded so 'sequences' finds 'sequence'."""
    found = []
    for word in re.findall(r"[a-z0-9']+", (text or "").lower()):
        if word in _STOP or len(word) < 2:
            continue
        found.append(word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word)
    return found


def search(query: str, limit: int = 6) -> list[dict[str, str]]:
    """Pages that best match some words. The title counts most, then the path, then the text."""
    wanted = list(dict.fromkeys(_words(query)))
    if not wanted:
        return []
    ranked: list[tuple[float, str, str]] = []
    for rel, text in _all_pages():
        body = _FRONT.sub("", text)
        title, path, words = _words(_title(rel, text)), _words(rel), _words(body)
        score, matched = 0.0, 0
        for word in wanted:
            hits = words.count(word)
            points = 6 * (word in title) + 3 * (word in path) + min(hits, 5) * 0.6
            matched += bool(points)
            score += points
        # A page about all of the words beats a page that repeats one of them.
        if matched:
            ranked.append((score * (matched / len(wanted)) ** 2, rel, text))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    results = []
    for _, rel, text in ranked[:limit]:
        body = _FRONT.sub("", text)
        lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.startswith(("#", "DataSift help article"))]
        best = max(lines, key=lambda ln: sum(w in _words(ln) for w in wanted), default="")
        results.append({"path": rel, "title": _title(rel, text), "excerpt": best[:240]})
    return results


def open_for(text: str, limit: int = OPEN_PAGES) -> list[tuple[str, str]]:
    """Pages the map would open for this message, via each page's see_when phrases.

    The most specific phrase wins when more pages match than fit, so "offer follow up" opens
    ahead of "offer".
    """
    question = (text or "").lower()
    if not question.strip():
        return []
    hits: list[tuple[int, str, str]] = []
    for rel, body in _all_pages():
        raw = _frontmatter(body).get("see_when") or []
        phrases = raw if isinstance(raw, list) else [str(raw)]
        longest = 0
        for phrase in phrases:
            needle = str(phrase).strip().lower()
            if len(needle) < 2:
                continue
            if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", question):
                longest = max(longest, len(needle))
        if longest:
            hits.append((longest, rel, body))
    hits.sort(key=lambda hit: (-hit[0], hit[1]))
    opened: list[tuple[str, str]] = []
    used = 0
    for _, rel, body in hits[:limit]:
        if opened and used + len(body) > OPEN_CHARS:
            continue
        used += len(body)
        opened.append((rel, body))
    return opened


def _feature_articles(text: str, pages: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The feature index opened. Attach the help article in that folder the question is about."""
    folders = [
        rel.rsplit("/", 1)[0]
        for rel, _ in pages
        if rel.startswith("datasift/features/") and rel.endswith("/index.md")
    ]
    if not folders:
        return pages
    bodies = dict(_all_pages())
    have = {rel for rel, _ in pages}
    added = 0
    for hit in search(text, limit=8):
        rel = hit["path"]
        if rel in have or not _is_article(rel):
            continue
        if not any(rel.startswith(folder + "/") for folder in folders):
            continue
        body = bodies.get(rel)
        if not body:
            continue
        if pages and sum(len(page) for _, page in pages) + len(body) > OPEN_CHARS:
            break
        pages.append((rel, body))
        have.add(rel)
        added += 1
        if added >= 2:
            break
    return pages


def opened_note(text: str) -> str:
    """The linked pages for this message, ready to sit next to the question."""
    pages = open_for(text)
    # A how-to question gets its help article too. Rooms where the agents have no tools can't search.
    if _HOW_TO.search(text or "") and not any(_is_article(rel) for rel, _ in pages):
        bodies = dict(_all_pages())
        article = next((hit["path"] for hit in search(text) if _is_article(hit["path"])), None)
        if article:
            pages.append((article, bodies[article]))
    pages = _feature_articles(text, pages)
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
    """The core pages, index first, then learnings. Library pages are opened when needed."""
    chunks = []
    for rel, text in _all_pages():
        if is_library(rel):
            continue
        # Search phrases are for open_for(), not instructions on every turn.
        # Keep the full page body, its revision date and all operator interview fields.
        if rel.startswith("datasift/"):
            meta = _frontmatter(text)
            if meta.get("type") in ("map", "concept", "person") and not (
                meta.keys() - {"type", "created", "updated", "tags", "see_when"}
            ):
                date = meta.get("updated") or meta.get("created")
                text = (f"Updated: {date}\n" if date else "") + _FRONT.sub("", text)
        chunks.append(f"## {rel}\n\n{text}")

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
        close = [hit["path"] for hit in search(target.replace("/", " ").replace("-", " "))]
        return f"No page at {path}. Closest pages: {', '.join(close) or 'none'}", True
    return _read(found), False


def navigation_tools():
    """Open the vault the way a linked brain is used: list, then read the page the map names."""
    from .skills import Tool

    def list_pages(args: dict) -> dict:
        folder = str(args.get("folder") or "").strip().strip("/").replace("\\", "/").removeprefix("brain/")
        pages = [rel for rel, _ in _all_pages() if not folder or rel.startswith(f"{folder}/")]
        return {"ok": True, "pages": pages}

    def search_pages(args: dict) -> dict:
        found = search(str(args.get("query") or ""))
        if not found:
            return {"ok": True, "pages": [], "note": "Nothing matched. Say the brain does not cover it."}
        return {"ok": True, "pages": found, "note": "Open the best one with brain_read before answering."}

    def read_page(args: dict) -> dict:
        text, missing = _page_text(str(args.get("path") or ""))
        if missing:
            return {"ok": False, "error": text}
        return {"ok": True, "path": str(args.get("path") or ""), "text": text}

    return [
        Tool(
            name="brain_search",
            skill="",
            schema={
                "name": "brain_search",
                "description": (
                    "Find brain pages by words. Use it for any DataSift how-to, feature, help article, "
                    "integration, plan or price question, and for customer case studies. Those pages are "
                    "not in your prompt. Then open the best match with brain_read."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "A few words, such as 'upload phone numbers'."}
                    },
                    "required": ["query"],
                },
            },
            run=search_pages,
        ),
        Tool(
            name="brain_list",
            skill="",
            schema={
                "name": "brain_list",
                "description": (
                    "List brain pages, all of them or one folder. To find a page by topic, use brain_search."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "description": "Optional folder, such as datasift/features/siftmap.",
                        }
                    },
                },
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
