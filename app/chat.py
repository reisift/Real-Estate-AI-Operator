"""The chat platform the team talks on: CHAT_PLATFORM=discord (default) or slack.

Everything outside the gateways posts and reads through here, so agents, skills, schedules and
handoffs work the same on both. Channel ids and reply targets are opaque strings: a Discord
channel id + message id, or a Slack channel id + thread ts.
"""
from __future__ import annotations

from types import ModuleType

from . import config


def api() -> ModuleType:
    if config.CHAT_PLATFORM == "slack":
        from . import slack_api

        return slack_api
    from . import discord_api

    return discord_api


def name() -> str:
    return "Slack" if config.CHAT_PLATFORM == "slack" else "Discord"


def max_message() -> int:
    return api().MAX_MESSAGE


def is_channel_id(channel: str | None) -> bool:
    return api().is_channel_id(channel)


def post_message(channel_id: str, text: str, *, agent: str, reply_to: str | None = None,
                 nonce: str | None = None) -> str | None:
    return api().post_message(channel_id, text, agent=agent, reply_to=reply_to, nonce=nonce)


def receipt(channel_id: str, *, agent: str, reply_to: str | None, nonce: str,
            message_id: str | None = None) -> None:
    """Confirm the ask landed. Discord gets a fist bump on their message, plus typing."""
    marked = bool(message_id) and api().react(channel_id, message_id, "👊", agent=agent)
    if config.CHAT_PLATFORM == "discord":
        api().typing(channel_id, agent=agent)
        if not marked:
            post_message(channel_id, "Got it.", agent=agent, reply_to=reply_to, nonce=nonce)
    elif not marked:
        post_message(channel_id, "Got it.", agent=agent, reply_to=reply_to, nonce=nonce)


def post(channel_id: str, text: str, *, agent: str, reply_to: str | None = None) -> bool:
    return api().post(channel_id, text, agent=agent, reply_to=reply_to)


def post_files(channel_id: str, files: list[dict], *, agent: str, after_message: str | None, nonce=None) -> bool:
    return api().post_files(channel_id, files, agent=agent, after_message=after_message, nonce=nonce)


def channel_id_for(channel: str, *, agent: str) -> str | None:
    return api().channel_id_for(channel, agent=agent)


def history(
    channel_id: str,
    *,
    agent: str,
    before: str | None = None,
    limit: int = 20,
    thread: str | None = None,
) -> list[dict]:
    return api().history(channel_id, agent=agent, before=before, limit=limit, thread=thread)
