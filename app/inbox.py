"""Register each message immediately. Debounce is a due time, never an untracked sleep."""
from __future__ import annotations

from . import conversation, quotes, spend
from .channels import Room, named_members
from .hello import CHAIN, is_hello_trigger, is_pitch_trigger


def dispatch(
    room: Room,
    channel_id: str,
    messages: list[tuple[str, str]],
    *,
    reply_to: str | None,
    thread: str | None = None,
    source: str,
    operator_id: str,
    delay: float = 0,
    voice: dict | None = None,
    reply_ref: str | None = None,
) -> list[dict]:
    if not channel_id or not operator_id or room.kind == "ignore" or not room.members:
        return []
    turns = []
    for message_id, text in messages:
        text = text.strip()
        if not text or not message_id:
            continue
        called = named_members(room, quotes.own_words(text) or text)  # A name in a quote isn't who they're talking to.
        payload = dict(
            text=text, channel_id=channel_id, operator_id=operator_id, thread=thread, room=room.name,
            room_kind=room.kind, members=list(room.members), first_message_id=message_id,
            reply_to=reply_to, reply_ref=reply_ref, called=called,
        )
        task_type = "operator_message"
        if voice:
            payload.update(voice=voice, speaker=voice["agent"])
        elif is_hello_trigger(text) or is_pitch_trigger(text):
            task_type = "introduce_self" if is_hello_trigger(text) else "pitch_datasift"
            chain = [a for a in CHAIN if a in room.members] if room.kind == "team" else list(room.members)
            payload.update(roster=[], chain_full=chain or list(room.members))
        elif spend.is_question(text):
            task_type = "spend"
            if len(called) != 1:
                names = spend._mentioned(room, text)
                called = names if len(names) == 1 else []
            payload["ledger_scope"] = called[0] if called else room.lead if room.kind == "agent" else ""
        row = conversation.register(
            room, payload, called=called, source=source, message_id=message_id,
            reply_to=reply_to, delay=delay, task_type=task_type,
        )
        if row:
            turns.append(row)
    return turns
