"""Hello World: the meet-the-team chain."""
from __future__ import annotations

from . import bus, chat

CHAIN = ["atlas", "diggs", "roma", "quinn"]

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
    # Strip mention tokens like <@123> (Discord) or <@U123> (Slack)
    while "<@" in t:
        start = t.find("<@")
        end = t.find(">", start)
        if end < 0:
            break
        t = (t[:start] + " " + t[end + 1 :]).strip()
    t = " ".join(t.split())
    return any(trigger in t for trigger in _HELLO_TRIGGERS)


def start_meet_the_team(channel_id: str, reply_to: str | None, chain: list[str] | None = None) -> dict:
    """The first agent says hello, then each hands the mic to the next, in the same channel."""
    chain = list(chain or CHAIN)
    if len(chain) > 1:
        names = [n.title() for n in chain]
        who = ", ".join(names[:-1]) + (", and " if len(names) > 2 else " and ") + names[-1]
        chat.post(
            channel_id,
            f"Hello World. Waking {who}. They'll introduce themselves and pass the mic.",
            agent=chain[0],
            reply_to=reply_to,
        )
    return bus.enqueue(
        target_agent=chain[0],
        task_type="introduce_self",
        payload={"greeting": "Hello World", "roster": [], "chain_full": chain},
        source="chat",
        slack_channel=channel_id,
        slack_thread=reply_to,
    )
