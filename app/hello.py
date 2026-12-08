"""Hello World: the meet-the-team chain."""
from __future__ import annotations

import re

from . import bus, chat
from .channels import MENTION_TOKEN
from .registry import load_agents

CHAIN = ["atlas", "diggs", "roma", "quinn"]

_HELLO_TRIGGERS = (
    "hello world",
    "good morning",
    "good morning team",
    "meet the team",
    "introduce yourselves",
    "introduce yourself",
)
# Words a greeting can carry besides the trigger and the agents' names. Any other word makes the
# message a request: "Good morning, pull 123 Main St" goes to an agent instead of the chain.
_GREETING_WORDS = frozenset(
    "hello hi hey yo howdy good morning afternoon evening world team everyone everybody all yall "
    "y'all guys folks crew meet the introduce yourselves yourself please pls can could would you "
    "and so ok okay now again let's lets us say to".split()
)


def is_hello_trigger(text: str) -> bool:
    """True only when the whole message is a greeting with a trigger phrase in it."""
    t = " ".join(MENTION_TOKEN.sub(" ", (text or "").lower().replace("’", "'")).split())
    if not any(trigger in t for trigger in _HELLO_TRIGGERS):
        return False
    names = {n for a in load_agents().values() for n in (a.name.lower(), (a.display_name or "").lower()) if n}
    return all(w in _GREETING_WORDS or w in names for w in re.findall(r"[a-z0-9']+", t))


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
