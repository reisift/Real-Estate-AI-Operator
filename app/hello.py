"""Hello World: the meet-the-team chain in Discord."""
from __future__ import annotations

from . import bus, discord_api

CHAIN = ["atlas", "diggs", "roma", "quinn", "candyman"]

_HELLO_TRIGGERS = (
    "hello world",
    "good morning",
    "good morning team",
    "meet the team",
    "introduce yourselves",
    "introduce yourself",
)


def is_hello_trigger(text: str) -> bool:
    t = (text or "").lower()
    # Strip Discord mention tokens like <@123>
    while "<@" in t:
        start = t.find("<@")
        end = t.find(">", start)
        if end < 0:
            break
        t = (t[:start] + " " + t[end + 1 :]).strip()
    t = " ".join(t.split())
    return any(trigger in t for trigger in _HELLO_TRIGGERS)


def start_meet_the_team(channel_id: str, reply_to: str | None) -> dict:
    """Atlas says hello → Diggs → Roma → Quinn → Candyman, replying in the same channel."""
    discord_api.post(
        channel_id,
        "Hello World. Waking Atlas, Diggs, Roma, Quinn, and Candyman — they'll "
        "introduce themselves and pass the mic.",
        agent="atlas",
        reply_to=reply_to,
    )
    return bus.enqueue(
        target_agent="atlas",
        task_type="introduce_self",
        payload={"greeting": "Hello World", "roster": [], "chain_full": CHAIN},
        source="discord",
        slack_channel=channel_id,
        slack_thread=reply_to,
    )
