"""Slack: one Socket Mode connection for the whole team. Started by `python -m app.gateway` when
CHAT_PLATFORM=slack. No public URL needed; the app connects out to Slack.

  SLACK_BOT_TOKEN  xoxb-...  (OAuth & Permissions → Bot User OAuth Token)
  SLACK_APP_TOKEN  xapp-...  (Basic Information → App-Level Tokens, scope connections:write)

The app hears every channel it's been invited to (events message.channels + message.groups).
Rooms come from channels.yaml. Turns are registered before the debounce, per operator and thread.

Setup: guides/HOW_TO_CREATE_THE_SLACK_APP.md
"""
from __future__ import annotations

import threading

from slack_sdk.socket_mode import SocketModeClient
from slack_sdk.socket_mode.request import SocketModeRequest
from slack_sdk.socket_mode.response import SocketModeResponse

from . import config, inbox, slack_api
from .channels import room_for

_HEARD_SUBTYPES = {None, "file_share", "thread_broadcast"}


def _on_message(event: dict) -> None:
    if event.get("bot_id") or event.get("subtype") not in _HEARD_SUBTYPES or event.get("channel_type") == "im":
        return
    channel_id = event.get("channel") or ""
    room = room_for(slack_api.channel_name(channel_id))
    if room.kind == "ignore":
        return
    thread = event.get("thread_ts")
    author = event.get("user") or ""
    inbox.dispatch(
        room, channel_id, [(event.get("ts") or "", event.get("text") or "")],
        reply_to=thread, thread=thread, source="slack", operator_id=author,
        delay=config.CHAT_DEBOUNCE_SECONDS,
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
