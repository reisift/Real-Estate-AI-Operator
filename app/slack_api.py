"""Slack Web API as one agent. The whole team is one Slack app; every message goes out under the
agent's own name and icon (scope chat:write.customize), so it reads like five teammates.

Implements the chat interface in app/chat.py (the Discord side is app/discord_api.py).
"""
from __future__ import annotations

import base64
import re

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from . import config
from .registry import load_agents

MAX_MESSAGE = 3500  # Slack accepts more, but long posts get collapsed behind "Show more"

_SKIP_SUBTYPES = {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "channel_name", "message_deleted"}

_client: WebClient | None = None
_bot_id: str | None = None
_channel_ids: dict[str, str] = {}
_channel_names: dict[str, str] = {}
_user_names: dict[str, str] = {}


def client() -> WebClient | None:
    global _client
    if not config.SLACK_BOT_TOKEN:
        return None
    if _client is None:
        _client = WebClient(token=config.SLACK_BOT_TOKEN)
    return _client


def is_channel_id(channel: str | None) -> bool:
    """Slack channel ids look like C0123ABCD (public), G… (private) or D… (direct message)."""
    return bool(re.fullmatch(r"[CGD][A-Z0-9]{8,}", str(channel or "")))


def _identity(agent: str) -> dict:
    found = load_agents().get(agent)
    identity = {"username": found.label if found else agent.title()}
    if found and found.icon:
        identity["icon_emoji"] = found.icon
    return identity


def to_mrkdwn(text: str) -> str:
    """Agents write Markdown; Slack bolds with one asterisk and links as <url|label>."""
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", text)


def react(channel_id: str, message_id: str, emoji: str, *, agent: str) -> bool:
    """Put one emoji on the operator's message. Slack names the fist bump `punch`."""
    c = client()
    if c is None or not is_channel_id(channel_id) or not message_id:
        return False
    name = {"👊": "punch"}.get(emoji, emoji.strip(":"))
    try:
        c.reactions_add(channel=channel_id, name=name, timestamp=message_id)
    except SlackApiError:
        return False
    return True


def post_message(channel_id: str, text: str, *, agent: str, reply_to: str | None = None,
                 nonce: str | None = None) -> str | None:
    """The new message's ts when Slack accepted it, else None. `reply_to` is a thread ts."""
    body = to_mrkdwn((text or "").strip())
    c = client()
    if c is None or not is_channel_id(channel_id):
        print(f"[slack] {agent} cannot post: missing client or channel", flush=True)
        return None
    try:
        response = c.chat_postMessage(
            channel=channel_id,
            text=body,
            thread_ts=reply_to or None,
            unfurl_links=False,
            **({"client_msg_id": nonce} if nonce else {}),
            **_identity(agent),
        )
    except SlackApiError as e:
        print(f"[slack] {agent} post failed {e.response.get('error')} channel={channel_id}", flush=True)
        return None
    return str(response.get("ts") or "") or None


def post(channel_id: str, text: str, *, agent: str, reply_to: str | None = None) -> bool:
    """True when Slack accepted the message."""
    return post_message(channel_id, text, agent=agent, reply_to=reply_to) is not None


def post_files(channel_id: str, files: list[dict], *, agent: str, after_message: str | None, nonce=None) -> bool:
    """files_upload_v2 has no message nonce. The dispatcher checkpoints each accepted file."""
    c = client()
    if c is None or not is_channel_id(channel_id):
        return False
    for f in files:
        if "content_b64" in f:
            content = base64.b64decode(f["content_b64"])
        else:
            content = f["content"].encode("utf-8") if isinstance(f["content"], str) else f["content"]
        try:
            response = c.files_upload_v2(
                channel=channel_id,
                file=content,
                filename=f["name"],
                title=f["name"],
                thread_ts=after_message or None,
            )
            if not response.get("ok"):
                return False
        except SlackApiError as e:
            print(f"[slack] {agent} file upload failed {e.response.get('error')} channel={channel_id}", flush=True)
            return False
    return True


def channel_id_for(name: str, *, agent: str) -> str | None:
    """Find a channel by name (cached). Private channels show up only after the app is invited."""
    wanted = (name or "").lstrip("#").lower()
    c = client()
    if c is None or not wanted:
        return None
    if wanted in _channel_ids:
        return _channel_ids[wanted]
    cursor = None
    try:
        while True:
            response = c.conversations_list(
                types="public_channel,private_channel", exclude_archived=True, limit=1000, cursor=cursor
            )
            for ch in response.get("channels") or []:
                _channel_names[ch["id"]] = ch["name"]
                if ch["name"].lower() == wanted:
                    _channel_ids[wanted] = ch["id"]
                    return ch["id"]
            cursor = (response.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                return None
    except SlackApiError as e:
        print(f"[slack] channel lookup failed {e.response.get('error')} name={wanted}", flush=True)
        return None


def channel_name(channel_id: str) -> str:
    """The channel's name without '#' (cached), or '' if Slack won't say."""
    if channel_id in _channel_names:
        return _channel_names[channel_id]
    c = client()
    if c is None:
        return ""
    try:
        name = c.conversations_info(channel=channel_id)["channel"].get("name") or ""
    except SlackApiError as e:
        print(f"[slack] channel info failed {e.response.get('error')} channel={channel_id}", flush=True)
        return ""
    _channel_names[channel_id] = name
    return name


def bot_id() -> str | None:
    """The team app's bot id (cached). Every agent posts through it."""
    global _bot_id
    c = client()
    if _bot_id is None and c is not None:
        try:
            _bot_id = c.auth_test().get("bot_id") or ""
        except SlackApiError:
            return None
    return _bot_id or None


def _user_name(user_id: str | None) -> str:
    if not user_id:
        return "someone"
    if user_id not in _user_names:
        name = "someone"
        c = client()
        try:
            user = c.users_info(user=user_id)["user"] if c else {}
            profile = user.get("profile") or {}
            name = profile.get("display_name") or profile.get("real_name") or user.get("name") or name
        except SlackApiError:
            pass
        _user_names[user_id] = name
    return _user_names[user_id]


def history(
    channel_id: str,
    *,
    agent: str,
    before: str | None = None,
    limit: int = 20,
    thread: str | None = None,
) -> list[dict]:
    """Earlier messages, oldest first, as {who: self|teammate|operator, name, text}.
    Inside a thread, that thread's messages; otherwise the channel's."""
    c = client()
    if c is None or not is_channel_id(channel_id) or limit <= 0:
        return []
    window = {"latest": before, "inclusive": False} if before else {}
    try:
        if thread:
            messages = c.conversations_replies(channel=channel_id, ts=thread, limit=limit, **window)["messages"]
        else:
            messages = list(reversed(c.conversations_history(channel=channel_id, limit=limit, **window)["messages"]))
    except SlackApiError as e:
        print(f"[slack] {agent} history failed {e.response.get('error')} channel={channel_id}", flush=True)
        return []
    me, my_name = bot_id(), _identity(agent)["username"]
    out = []
    for m in messages:
        text = (m.get("text") or "").strip()
        if not text or m.get("subtype") in _SKIP_SUBTYPES:
            continue
        if m.get("bot_id"):
            name = m.get("username") or (m.get("bot_profile") or {}).get("name") or "teammate"
            who = "self" if m.get("bot_id") == me and name == my_name else "teammate"
        else:
            who, name = "operator", _user_name(m.get("user"))
        out.append({"who": who, "name": name, "text": text})
    return out
