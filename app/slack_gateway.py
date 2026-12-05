"""Slack: one Socket Mode connection for the whole team. Started by `python -m app.gateway` when
CHAT_PLATFORM=slack. No public URL needed; the app connects out to Slack.

  SLACK_BOT_TOKEN  xoxb-...  (OAuth & Permissions → Bot User OAuth Token)
  SLACK_APP_TOKEN  xapp-...  (Basic Information → App-Level Tokens, scope connections:write)

The app hears every channel it's been invited to (events message.channels + message.groups).
Rooms come from channels.yaml (app/channels.py). The operator's messages are held for
CHAT_DEBOUNCE_SECONDS per channel (per thread when they write inside a thread), then the agent
sees the whole burst as one turn. Replies go in the channel, or in the thread they wrote in.

Setup: guides/HOW_TO_CREATE_THE_SLACK_APP.md
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

from slack_sdk.socket_mode import SocketModeClient
from slack_sdk.socket_mode.request import SocketModeRequest
from slack_sdk.socket_mode.response import SocketModeResponse

from . import config, inbox, slack_api
from .channels import Room, room_for

_HEARD_SUBTYPES = {None, "file_share", "thread_broadcast"}


@dataclass
class _Burst:
    channel_id: str
    thread: str | None
    room: Room
    messages: list[tuple[str, str]] = field(default_factory=list)
    timer: threading.Timer | None = None


_bursts: dict[tuple[str, str], _Burst] = {}
_lock = threading.Lock()


def _flush(key: tuple[str, str]) -> None:
    with _lock:
        burst = _bursts.pop(key, None)
    if burst is not None:
        inbox.dispatch(
            burst.room,
            burst.channel_id,
            burst.messages,
            reply_to=burst.thread,
            thread=burst.thread,
            source="slack",
        )


def _on_message(event: dict) -> None:
    if event.get("bot_id") or event.get("subtype") not in _HEARD_SUBTYPES or event.get("channel_type") == "im":
        return
    channel_id = event.get("channel") or ""
    room = room_for(slack_api.channel_name(channel_id))
    if room.kind == "ignore":
        return
    thread = event.get("thread_ts")
    key = (channel_id, thread or "")
    with _lock:
        burst = _bursts.get(key)
        if burst is None:
            burst = _Burst(channel_id=channel_id, thread=thread, room=room)
            _bursts[key] = burst
        burst.messages.append((event.get("ts") or "", event.get("text") or ""))
        if burst.timer is not None:
            burst.timer.cancel()
        burst.timer = threading.Timer(config.CHAT_DEBOUNCE_SECONDS, _flush, args=(key,))
        burst.timer.daemon = True
        burst.timer.start()
        count = len(burst.messages)
    print(
        f"[slack] hold room=#{room.name} kind={room.kind} thread={bool(thread)} "
        f"count={count} wait={config.CHAT_DEBOUNCE_SECONDS}s",
        flush=True,
    )


def _on_request(client: SocketModeClient, req: SocketModeRequest) -> None:
    client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
    if req.type != "events_api":
        return
    event = (req.payload or {}).get("event") or {}
    if event.get("type") == "message":
        _on_message(event)


def ready() -> str | None:
    """None when the app can connect, else what's missing."""
    missing = [n for n in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN") if not getattr(config, n)]
    if missing:
        return f"missing {' and '.join(missing)} (guides/HOW_TO_CREATE_THE_SLACK_APP.md)"
    return None


def run() -> None:
    client = SocketModeClient(app_token=config.SLACK_APP_TOKEN, web_client=slack_api.client())
    client.socket_mode_request_listeners.append(_on_request)
    client.connect()
    who = slack_api.client().auth_test()
    print(f"[slack] connected as {who.get('user')} in {who.get('team')}", flush=True)
    threading.Event().wait()
