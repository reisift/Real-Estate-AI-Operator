"""Discord REST as one agent. Each employee has their own bot token.

Implements the chat interface in app/chat.py (the Slack side is app/slack_api.py).
"""
from __future__ import annotations

import base64
import json
from urllib.parse import quote

import httpx

from . import config

_API = "https://discord.com/api/v10"
MAX_MESSAGE = 2000  # Discord rejects anything longer than this.

_bot_ids: dict[str, str] = {}


def is_channel_id(channel: str | None) -> bool:
    """Discord snowflakes are long digit strings."""
    s = str(channel or "")
    return s.isdigit() and len(s) >= 16


def token_for(agent: str) -> str:
    return config.DISCORD_BOT_TOKENS.get(agent, "")


def _headers(token: str) -> dict:
    return {"Authorization": f"Bot {token}", "Content-Type": "application/json"}


def _chunk(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    """Split a long message into <=limit pieces so Discord never cuts one off.

    Breaks on a paragraph gap, then a line break, then a space — never mid-word.
    """
    body = (text or "").strip()
    if not body:
        return []
    chunks: list[str] = []
    while len(body) > limit:
        window = body[:limit]
        cut = window.rfind("\n\n")
        if cut < limit // 2:
            cut = window.rfind("\n")
        if cut < limit // 2:
            cut = window.rfind(" ")
        if cut <= 0:
            cut = limit
        piece = body[:cut].strip()
        if piece:
            chunks.append(piece)
        body = body[cut:].strip()
    if body:
        chunks.append(body)
    return chunks


def typing(channel_id: str, *, agent: str) -> None:
    token = token_for(agent)
    if token and is_channel_id(channel_id):
        httpx.post(f"{_API}/channels/{channel_id}/typing", headers=_headers(token), timeout=3)


def react(channel_id: str, message_id: str, emoji: str, *, agent: str) -> bool:
    """Put one emoji on the operator's message. False when Discord did not accept it."""
    token = token_for(agent)
    if not (token and is_channel_id(channel_id) and is_channel_id(message_id) and emoji):
        return False
    try:
        response = httpx.put(
            f"{_API}/channels/{channel_id}/messages/{message_id}/reactions/{quote(emoji)}/@me",
            headers=_headers(token), timeout=3,
        )
    except httpx.HTTPError:
        return False
    return response.status_code in (200, 204)


def post_message(
    channel_id: str,
    text: str,
    *,
    agent: str,
    reply_to: str | None = None,
    nonce: str | None = None,
) -> str | None:
    """The last new message id when Discord accepted the posts, else None.

    The first piece replies to the question. Anything past 2,000 characters is the next post.
    """
    chunks = _chunk(text)
    if not chunks:
        return None
    token = token_for(agent)
    if not token or not is_channel_id(channel_id):
        print(f"[discord] {agent} cannot post: missing token or channel", flush=True)
        return None
    last_id: str | None = None
    for i, piece in enumerate(chunks):
        payload: dict = {"content": piece, "allowed_mentions": {"parse": [], "replied_user": False}}
        if nonce:
            payload.update(nonce=f"{nonce.replace('-', '')[:20]}:{i}", enforce_nonce=True)
        if reply_to and i == 0:
            payload["message_reference"] = {"message_id": reply_to, "fail_if_not_exists": False}
        response = httpx.post(
            f"{_API}/channels/{channel_id}/messages",
            headers=_headers(token),
            json=payload,
            timeout=20,
        )
        if response.status_code >= 300:
            print(
                f"[discord] {agent} post failed {response.status_code} channel={channel_id}",
                flush=True,
            )
            return last_id
        last_id = str(response.json().get("id") or "") or last_id
    return last_id


def post(
    channel_id: str,
    text: str,
    *,
    agent: str,
    reply_to: str | None = None,
) -> bool:
    """True when Discord accepted the message."""
    return post_message(channel_id, text, agent=agent, reply_to=reply_to) is not None


def post_file(channel_id: str, filename: str, content: bytes, *, agent: str, text: str = "",
              reply_to: str | None = None, nonce: str | None = None) -> bool:
    """Upload one file (needs Attach Files). True when Discord accepted it."""
    token = token_for(agent)
    if not token or not is_channel_id(channel_id):
        print(f"[discord:stub] {agent} -> {channel_id} file={filename} ({len(content)} bytes)", flush=True)
        return False
    parts = _chunk(text)
    payload = {"content": parts[0] if parts else "", "attachments": [{"id": 0, "filename": filename}],
               "allowed_mentions": {"parse": [], "replied_user": False}}
    if reply_to:
        payload["message_reference"] = {"message_id": reply_to, "fail_if_not_exists": False}
    if nonce:
        payload.update(nonce=nonce.replace("-", "")[:24], enforce_nonce=True)
    response = httpx.post(
        f"{_API}/channels/{channel_id}/messages",
        headers={"Authorization": f"Bot {token}"},
        data={"payload_json": json.dumps(payload)},
        files={"files[0]": (filename, content)},
        timeout=60,
    )
    if response.status_code >= 300:
        print(f"[discord] {agent} file upload failed {response.status_code} channel={channel_id}", flush=True)
        return False
    for piece in parts[1:]:
        follow = httpx.post(
            f"{_API}/channels/{channel_id}/messages",
            headers=_headers(token),
            json={"content": piece, "allowed_mentions": {"parse": ["users"]}},
            timeout=20,
        )
        if follow.status_code >= 300:
            print(f"[discord] {agent} post failed {follow.status_code} channel={channel_id}", flush=True)
            return False
    return True


def start_thread(channel_id: str, message_id: str, name: str, *, agent: str) -> str | None:
    """Open a thread on a message (needs Create Public Threads). The thread id, or None."""
    token = token_for(agent)
    if not token:
        return None
    response = httpx.post(
        f"{_API}/channels/{channel_id}/messages/{message_id}/threads",
        headers=_headers(token),
        json={"name": name[:100], "auto_archive_duration": 1440},
        timeout=20,
    )
    if response.status_code >= 300:
        print(f"[discord] {agent} thread failed {response.status_code} channel={channel_id}", flush=True)
        return None
    return str(response.json().get("id") or "") or None


_channel_ids: dict[tuple[str, str], str] = {}


def channel_id_for(name: str, *, agent: str) -> str | None:
    """Find a text channel by name in the servers this agent's bot is in (cached)."""
    wanted = (name or "").lstrip("#").lower()
    key = (agent, wanted)
    if key in _channel_ids:
        return _channel_ids[key]
    token = token_for(agent)
    if not token or not wanted:
        return None
    try:
        guilds = httpx.get(f"{_API}/users/@me/guilds", headers=_headers(token), timeout=20).json()
        for guild in guilds if isinstance(guilds, list) else []:
            channels = httpx.get(f"{_API}/guilds/{guild['id']}/channels", headers=_headers(token), timeout=20).json()
            for ch in channels if isinstance(channels, list) else []:
                if ch.get("type") == 0 and (ch.get("name") or "").lower() == wanted:
                    _channel_ids[key] = str(ch["id"])
                    return _channel_ids[key]
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    return None


def bot_user_id(agent: str) -> str | None:
    """The agent's own Discord user id (cached), so history can tell its turns apart."""
    if agent in _bot_ids:
        return _bot_ids[agent]
    token = token_for(agent)
    if not token:
        return None
    response = httpx.get(f"{_API}/users/@me", headers=_headers(token), timeout=20)
    if response.status_code >= 300:
        return None
    _bot_ids[agent] = str(response.json().get("id") or "")
    return _bot_ids[agent] or None


def recent_messages(
    channel_id: str,
    *,
    agent: str,
    before: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """Messages before `before`, oldest first. Empty on any failure (needs Read Message History)."""
    token = token_for(agent)
    if not token or not is_channel_id(channel_id) or limit <= 0:
        return []
    params: dict = {"limit": min(limit, 100)}
    if before:
        params["before"] = before
    try:
        response = httpx.get(
            f"{_API}/channels/{channel_id}/messages",
            headers=_headers(token),
            params=params,
            timeout=20,
        )
    except httpx.HTTPError:
        return []
    if response.status_code >= 300:
        print(
            f"[discord] {agent} history failed {response.status_code} channel={channel_id}",
            flush=True,
        )
        return []
    return list(reversed(response.json()))


def post_files(channel_id: str, files: list[dict], *, agent: str, after_message: str | None, nonce=None) -> bool:
    """Stay in the original channel or Discord thread. Never create a second destination on retry."""
    for index, f in enumerate(files):
        if "content_b64" in f:
            content = base64.b64decode(f["content_b64"])
        else:
            content = f["content"].encode("utf-8") if isinstance(f["content"], str) else f["content"]
        key = f"{index}:{nonce}" if nonce else None
        if not post_file(channel_id, f["name"], content, agent=agent, reply_to=after_message, nonce=key):
            return False
    return True


def _author_name(author: dict) -> str:
    return author.get("global_name") or author.get("username") or "someone"


def history(
    channel_id: str,
    *,
    agent: str,
    before: str | None = None,
    limit: int = 20,
    thread: str | None = None,
) -> list[dict]:
    """Earlier messages, oldest first, as {who: self|teammate|operator, name, text}.
    Discord threads are channels of their own, so `thread` is unused."""
    raw = recent_messages(channel_id, agent=agent, before=before, limit=limit)
    if not raw:
        return []
    me = bot_user_id(agent)
    out = []
    for m in raw:
        text = (m.get("content") or "").strip()
        if not text:
            continue
        author = m.get("author") or {}
        if me and str(author.get("id")) == me:
            who = "self"
        elif author.get("bot"):
            who = "teammate"
        else:
            who = "operator"
        out.append({"who": who, "name": _author_name(author), "text": text})
    return out
