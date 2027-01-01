"""Operator brain: a linked vault under brain/, plus durable learnings.

Nothing in this folder is private. Every agent, in every channel, can open all of it.

Three shelves, so a prompt carries only what the turn can use:

- Core, in every prompt for every agent: the operator pages at brain/*.md and any page whose
  frontmatter says `load: always`. A root page that says `load: open` is not core.
- Lane, in one agent's prompt: the pages listed under `brain:` in that agent's agent.yaml.
  Roma's methodology pages ride with Roma, not with Atlas.
- Shelf, everything else: opened next to the message when its `see_when` phrases match,
  or found with brain_search and opened with brain_read.

`index.md` is the map and is core, so every agent can see what exists before opening it.
Pages point at each other with [[wikilinks]]. An empty interview page is not a fact and
does not override the page it links to.

`open_for` pulls the pages whose `see_when` phrases match the operator's message, so the
linked page sits next to the question. `search` finds a page from any words.

Learnings — company-scoped `kv_state` key `brain:learned:<company>` (survives Fly); optional local
Markdown mirror. The unscoped `brain:learned` key and `brain/learned.md` belong only to unconfigured
local use. An inferred lesson goes through review. An immediate write needs a trusted operator
instruction established by the runtime.

Never invent company facts. Never store full phone numbers or one-off seller dossiers.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, learning, lesson_access, privacy, state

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


def _note_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [n for n in raw if isinstance(n, dict)]
    return []


def _company() -> str | None:
    try:
        return learning.company_id()
    except learning.CompanyError:
        return None


def _learned_name() -> str | None:
    if not lesson_access.readable():
        return None
    try:
        return learning.learned_file()
    except learning.CompanyError:
        return None


def _is_learned_page(rel: str) -> bool:
    name = Path(rel).name.casefold()
    return name == LEARNED_FILE or (name.startswith("learned.") and name.endswith(".md"))


def _same_learned_page(left: str | None, right: str | None) -> bool:
    return bool(left and right and Path(left).name.casefold() == Path(right).name.casefold())


def _notes() -> list[dict[str, Any]]:
    cid = _company()
    if cid is None or not lesson_access.readable():
        return []
    notes = _note_list(state.get(learning.learned_key(cid)))
    if learning.unconfigured_local():
        seen = {(n.get("at"), n.get("fact")) for n in notes}
        for note in _note_list(state.get(LEARNED_KEY)):
            key = (note.get("at"), note.get("fact"))
            if key not in seen:
                notes.append(note)
    return notes


def _all_pages() -> list[tuple[str, str]]:
    """Every markdown file under brain/. index.md first, then the rest. Other companies' learned files stay hidden."""
    root = _root()
    if not root.is_dir():
        return []
    current = _learned_name()
    pages: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        if _is_learned_page(rel) and not _same_learned_page(rel, current):
            continue
        text = _read(path)
        if not text:
            continue
        pages.append((rel, text))
    pages.sort(key=lambda item: (item[0] != "index.md", item[0]))
    return pages


def is_library(rel: str) -> bool:
    """A page below a top folder: a feature page, help article or case study."""
    parts = rel.split("/")
    if len(parts) <= 2:
        return False
    return not (len(parts) == 3 and parts[2] == "index.md")


def is_core(rel: str, text: str) -> bool:
    """In every prompt: a root operator page, or a page marked `load: always`."""
    load = str(_frontmatter(text).get("load") or "").strip().lower()
    if load:
        return load == "always"
    return "/" not in rel


def lane_pages(lane: list[str] | tuple[str, ...]) -> list[tuple[str, str]]:
    """The agent.yaml `brain:` pages that exist, as (path, text). Core pages are skipped."""
    bodies = dict(_all_pages())
    found: list[tuple[str, str]] = []
    for entry in lane or ():
        path = _resolve(str(entry))
        if path is None:
            continue
        rel = path.relative_to(_root()).as_posix()
        text = bodies.get(rel, "")
        if text and not is_core(rel, text) and rel not in dict(found):
            found.append((rel, text))
    return found


def missing_lane_pages(lane: list[str] | tuple[str, ...]) -> list[str]:
    return [str(entry) for entry in lane or () if _resolve(str(entry)) is None]


def loaded(lane: list[str] | tuple[str, ...] = ()) -> set[str]:
    """Every page already in an agent's prompt, so a turn does not open it twice."""
    core = {rel for rel, text in _all_pages() if is_core(rel, text)}
    return core | {rel for rel, _ in lane_pages(lane)}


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
    if rel.casefold().endswith(".md"):
        rel = rel[:-3]
    direct = root / f"{rel}.md"
    found = direct if direct.is_file() else None
    if found is None:
        want = f"{rel}.md".lower()
        if root.is_dir():
            for path in root.rglob("*.md"):
                if path.relative_to(root).as_posix().lower() == want:
                    found = path
                    break
    if found is None:
        return None
    shown = found.relative_to(root).as_posix()
    requested = Path(rel).name
    if not requested.endswith(".md"):
        requested = f"{requested}.md"
    if (_is_learned_page(shown) or _is_learned_page(requested)) and not _same_learned_page(shown, _learned_name()):
        return None
    return found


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
    learned_name = _learned_name() or LEARNED_FILE
    for note in _notes():
        fact = str(note.get("fact") or "").strip()
        if not fact:
            continue
        words = _words(fact)
        score, matched = 0.0, 0
        for word in wanted:
            hits = words.count(word)
            points = min(hits, 5) * 0.6
            matched += bool(points)
            score += points
        if matched:
            ranked.append((score * (matched / len(wanted)) ** 2, learned_name, fact))
    try:
        approved_rows = learning.approved_for()
    except learning.CompanyError:
        approved_rows = []
    for row in approved_rows:
        fact = str(row.get("lesson") or "").strip()
        if not fact:
            continue
        words = _words(fact)
        score, matched = 0.0, 0
        for word in wanted:
            hits = words.count(word)
            points = min(hits, 5) * 0.6
            matched += bool(points)
            score += points
        if matched:
            ranked.append((score * (matched / len(wanted)) ** 2, "approved-lessons", fact))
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


def opened_note(text: str, *, skip: set[str] | frozenset[str] = frozenset(), can_search: bool = True) -> str:
    """The linked pages for this message, ready to sit next to the question.

    `skip` is what the prompt already carries. A room with no tools (`can_search` False)
    cannot call brain_search, so a question that matched no phrase opens the best search hit.
    """
    pages = open_for(text)
    # A how-to question gets its help article too. Rooms where the agents have no tools can't search.
    if _HOW_TO.search(text or "") and not any(_is_article(rel) for rel, _ in pages):
        bodies = dict(_all_pages())
        article = next((hit["path"] for hit in search(text) if _is_article(hit["path"])), None)
        if article:
            pages.append((article, bodies[article]))
    pages = _feature_articles(text, pages)
    pages = [(rel, body) for rel, body in pages if rel not in skip]
    if not pages and not can_search and "?" in (text or ""):
        bodies = dict(_all_pages())
        for hit in search(text, limit=4):
            if hit["path"] in skip:
                continue
            body = bodies.get(hit["path"], "")
            if body and len(body) <= OPEN_CHARS:
                pages.append((hit["path"], body))
                break
    if not pages:
        return ""
    chunks = [
        "Opened from the brain for this message. index.md is the map, and these are the pages "
        "it points at. Answer from them. An earlier reply in this channel does not override a page."
    ]
    for rel, body in pages:
        chunks.append(f"## {rel}\n\n{body}")
    return "\n\n".join(chunks)


def _prompt_page(rel: str, text: str) -> str:
    # Search phrases are for open_for(), not instructions on every turn.
    # Keep the full page body, its revision date and all operator interview fields.
    if rel.startswith(("datasift/", "sales/")):
        meta = _frontmatter(text)
        if meta.get("type") in ("map", "concept", "person", "index") and not (
            meta.keys() - {"type", "created", "updated", "tags", "see_when", "load"}
        ):
            date = meta.get("updated") or meta.get("created")
            text = (f"Updated: {date}\n" if date else "") + _FRONT.sub("", text)
    return f"## {rel}\n\n{text}"


def render_lane(lane: list[str] | tuple[str, ...]) -> str:
    """One agent's lane pages from agent.yaml `brain:`. Empty when it has none."""
    return "\n\n".join(_prompt_page(rel, text) for rel, text in lane_pages(lane))


def render() -> str:
    """The core pages, index first, then learnings. Lane and shelf pages are opened when needed."""
    chunks = [_prompt_page(rel, text) for rel, text in _all_pages() if is_core(rel, text)]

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

    try:
        approved = learning.render_company()
    except learning.CompanyError:
        approved = ""
    if approved:
        chunks.append(approved)

    return "\n\n".join(chunks)


def record(agent: str, page: str, fact: str, source: str = "", instruction: dict[str, Any] | None = None) -> dict[str, Any]:
    """Append one durable fact. Immediate writes need a trusted operator instruction."""
    page = (page or "learned").strip().lower()
    if page.endswith(".md"):
        page = page[:-3]
    if page not in PAGE_KEYS:
        return {"ok": False, "error": f"page must be one of: {', '.join(PAGE_KEYS)}"}

    raw = (fact or "").strip()
    if not learning.trusted_operator_fact(instruction, raw):
        return {
            "ok": False,
            "saved": False,
            "error": (
                "Direct brain writes need an authorized operator instruction for this exact fact. "
                "Propose a lesson for review instead of writing shared memory."
            ),
        }
    if reason := learning.blocked_reason(raw, source or ""):
        return {
            "ok": False,
            "error": reason + " Propose a lesson for review instead of writing shared memory.",
        }
    try:
        cid = learning.company_id()
    except learning.CompanyError:
        return {"ok": False, "error": "Invalid company id."}
    if instruction.get("company") is not None and instruction["company"] != cid:
        return {"ok": False, "saved": False, "error": "This request was made for another company. Nothing was saved."}
    fact = privacy.mask_text(raw)
    if len(fact) < 8:
        return {"ok": False, "error": "fact is too short"}
    if len(fact) > MAX_FACT_CHARS:
        return {"ok": False, "error": "Ask for a shorter fact. Text is never truncated."}
    source = privacy.mask_text((source or "").strip())[:120]
    agent = (agent or "?").strip().lower() or "?"

    note = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "agent": agent,
        "page": page,
        "fact": fact,
        "source": source,
        "company": cid,
    }
    once = str(instruction.get("once") or "")
    if once:
        note["instruction"] = once

    def insert(old: Any) -> tuple[Any, Any]:
        notes = _note_list(old)
        if once and (earlier := next((n for n in notes if n.get("instruction") == once), None)):
            return notes, (earlier, False)
        notes.append(note)
        return notes[-MAX_LEARNED:], (note, True)

    note, fresh = state.update(learning.learned_key(cid), insert)
    page, fact = note["page"], note["fact"]

    file_ok = _append_learned_file(note) if fresh else False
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
    name = _learned_name()
    if not name:
        return False
    path = _root() / name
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
    target = rel[:-3] if rel.casefold().endswith(".md") else rel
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


def update_tool(agent_name: str, instruction: dict[str, Any] | None = None):
    """Builtin tool every agent gets — same shape as skills.Tool. Only the runtime supplies `instruction`."""
    from .skills import Tool

    def run(args: dict) -> dict:
        fact, source = str(args.get("fact") or ""), str(args.get("source") or "")
        if instruction:
            exact = str(instruction.get("fact") or "")
            if " ".join(fact.split()).rstrip(".!").casefold() == exact.rstrip(".!").casefold():
                fact = exact  # What gets saved is always the operator's own text.
            source = str(instruction.get("source") or "operator said")
        return record(
            agent=agent_name,
            page=str(args.get("page") or "learned"),
            fact=fact,
            source=source,
            instruction=instruction,
        )

    return Tool(
        name="update_brain",
        skill="",
        schema={
            "name": "update_brain",
            "description": (
                "Save a durable fact only when the operator explicitly asked in this message, such as "
                "'Remember that <fact>'. Copy their fact word for word. Model conclusions, guesses "
                "and inferred lessons must go through propose_lesson for review. Do NOT save one-off "
                "seller records, property details, full phone numbers, email addresses, or guesses. "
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
