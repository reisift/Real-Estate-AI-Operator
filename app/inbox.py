"""Operator messages → tasks on the bus. Both gateways (Discord, Slack) hand their bursts here.

  team room    hello world → the whole meet-the-team chain; else the agent named, else the lead
  agent room   that agent (hello world → just their intro)
  shared room  hello world → the members' chain; else the member named, else the first member
"""
from __future__ import annotations

from . import bus
from .channels import Room, addressed
from .hello import CHAIN, is_hello_trigger, is_pitch_trigger, start_datasift_pitch, start_meet_the_team


def dispatch(
    room: Room,
    channel_id: str,
    messages: list[tuple[str, str]],
    *,
    reply_to: str | None,
    thread: str | None = None,
    source: str,
) -> None:
    """`messages` is the burst as (message id, text), oldest first."""
    lines = [text.strip() for _, text in messages if text.strip()]
    if not lines or room.kind == "ignore" or not room.members:
        return
    combined = "\n".join(lines)
    pure_hello = len(lines) == 1 and is_hello_trigger(combined)
    pure_pitch = len(lines) == 1 and is_pitch_trigger(combined)
    print(
        f"[{source}] flush room=#{room.name} kind={room.kind} messages={len(lines)} "
        f"hello={pure_hello} pitch={pure_pitch}",
        flush=True,
    )
    if pure_hello:
        chain = [a for a in CHAIN if a in room.members] if room.kind == "team" else list(room.members)
        start_meet_the_team(channel_id, reply_to, chain=chain)
        return
    if pure_pitch:
        chain = [a for a in CHAIN if a in room.members] if room.kind == "team" else list(room.members)
        start_datasift_pitch(channel_id, reply_to, chain=chain)
        return
    bus.enqueue(
        target_agent=addressed(room, combined),
        task_type="operator_message",
        payload={
            "text": combined,
            "channel_id": channel_id,
            "first_message_id": messages[0][0],
            "thread": thread,
            "room": room.name,
            "room_kind": room.kind,
            "members": list(room.members),
        },
        source=source,
        slack_channel=channel_id,
        slack_thread=reply_to,
    )
