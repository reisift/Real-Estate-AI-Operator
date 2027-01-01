"""Short, fenced leases for Discord voice. No process-local roster or agent-wide mailbox.

Only the elected listener sends audio to Scribe. Only the holder of `playing`
may start playback. A session is one invitation, not a bot or a channel name.
"""
from __future__ import annotations

import re
import time
import uuid

from . import bus, origin, speech

LEASE = 6.0


def _key(room_id):
    return f"voice-room:{room_id}"


def _destination(member, operator, room_id):
    # A different person in the call cannot inherit the inviter's private thread.
    return member["channel"] if member["operator"] == operator else room_id


def _linked(room, room_id, operator, channel):
    return any(_destination(m, operator, room_id) == channel for m in room["members"].values())


def _read(tx, room_id, now, *, lock=False, replacing=None):
    room = tx.get(_key(room_id), lock=lock) or {"members": {}, "queue": [], "speakers": {}, "talking": {}}
    members = room["members"]
    for name, member in list(members.items()):
        if member["until"] <= now or name == replacing:
            del members[name]
    # Each opt-in lasts only while at least one invitation still links this conversation.
    room["chat_copies"] = [pair for pair in room.get("chat_copies", []) if _linked(room, room_id, *pair)]
    sessions = {m["session"] for m in members.values()}
    if room.get("listener") not in sessions:
        room["listener"] = None
        room["talking"].clear()
    room["talking"] = {k: v for k, v in room["talking"].items() if v["until"] > now}
    room["queue"] = [item for item in room["queue"] if item["session"] in sessions and item["expires"] > now]
    if (room.get("playing") or {}).get("session") not in sessions:
        room.pop("playing", None)
    room["speakers"] = {op: name for op, name in room["speakers"].items() if name in members}
    return room


def _member(room, voice):
    member = room["members"].get(voice["agent"])
    return member if member and member["session"] == voice["session"] else None


def join(room_id: str, agent: str, channel: str, operator: str) -> dict:
    voice = dict(room=room_id, agent=agent, session=str(uuid.uuid4()))
    now = time.time()
    with bus.transaction(_key(room_id)) as tx:
        room = _read(tx, room_id, now, replacing=agent)
        room["members"][agent] = dict(session=voice["session"], channel=channel, operator=operator,
                                      until=now + LEASE, since=now, stop=0)
        if not room["listener"]:
            room["listener"] = voice["session"]
        tx.put(_key(room_id), room)
        tx.put(f"linked:discord:{channel}:-:{operator}", voice)
    return voice


def leave(voice):
    with bus.transaction(_key(voice["room"])) as tx:
        room = _read(tx, voice["room"], time.time())
        if not _member(room, voice):
            return
        del room["members"][voice["agent"]]
        room["queue"] = [q for q in room["queue"] if q["session"] != voice["session"]]
        if room["listener"] == voice["session"]:
            room["listener"] = None
            room["talking"].clear()
        if room.get("playing", {}).get("session") == voice["session"]:
            room.pop("playing")
        tx.put(_key(voice["room"]), room if room["members"] else {})


def operator_left(voice, operator):
    """A human may leave or move while the invited bots stay connected."""
    with bus.transaction(_key(voice["room"])) as tx:
        room = _read(tx, voice["room"], time.time())
        if not _member(room, voice):
            return
        copies = [pair for pair in room["chat_copies"] if pair[0] != operator]
        queue = [q for q in room["queue"] if q["task_id"] or q["operator"] != operator]
        if copies != room["chat_copies"] or queue != room["queue"]:
            room.update(chat_copies=copies, queue=queue)
            tx.put(_key(voice["room"]), room)


def _copies(room, operator, channel, action, *, speaker=None):
    pair = [operator, channel]
    copies = room["chat_copies"]
    if action == "on" and pair not in copies:
        copies.append(pair)
    elif action == "off" and pair in copies:
        copies.remove(pair)
    notice = f"Chat copies are {'on' if pair in copies else 'off'} for this call."
    if speaker or action != "status":
        # A newer setting supersedes an unsaid confirmation, never a task or its receipt.
        scope = f"discord:{channel}:-:{operator}"
        room["queue"] = [q for q in room["queue"] if q["task_id"] or q["scope"] != scope]
        if speaker:
            _queue(room, speaker, operator, scope, notice)
    return notice


def chat_copies(room_id, operator, channel, action):
    """A text control must come from this person's live voice room and linked text channel."""
    if not room_id:
        return None
    with bus.transaction(_key(room_id)) as tx:
        room = _read(tx, room_id, time.time())
        if not _linked(room, room_id, operator, channel):
            return None
        notice = _copies(room, operator, channel, action)
        if action != "status":
            tx.put(_key(room_id), room)
        return notice


def _queue(room, voice, operator, scope, text, *, task_id=None, receipt=True, priority=bus.LIVE, brief=False):
    room["queue"].append(dict(
        id=str(uuid.uuid4()), task_id=task_id, scope=scope, session=voice["session"],
        agent=voice["agent"], operator=operator, receipt=receipt, brief=brief, priority=priority,
        text=text, expires=time.time() + (5 if receipt and task_id else 300),
    ))
    room["queue"].sort(key=lambda q: (
        q["priority"],
        0 if q.get("receipt") and q.get("task_id") else 1 if q.get("brief") else 2,
    ))


def enqueue(tx, row, text: str, *, receipt=False, only_if_unmirrored=False, brief=False) -> bool:
    """Decide whether speech can replace a post under the same lock that queues it."""
    payload = row["payload"]
    voice = payload.get("voice")
    if not isinstance(voice, dict) or not text:
        return False
    now = time.time()
    room = _read(tx, voice["room"], now, lock=True)
    member = _member(room, voice)
    if not member or member["stop"] >= bus.timestamp(row["created_at"]):
        return False
    operator = payload["operator_id"]
    channel = _destination(member, operator, voice["room"])
    if channel != row["slack_channel"] or (only_if_unmirrored and [operator, channel] in room["chat_copies"]):
        return False
    task_id = str(row["id"])
    # Keep an unsaid receipt when the assignment line is queued, and keep that line
    # until it is spoken. The final answer still replaces an unsaid receipt.
    room["queue"] = [item for item in room["queue"]
                     if item["task_id"] != task_id
                     or item.get("brief")
                     or (brief and item.get("receipt"))]
    if not receipt and not brief and room.get("playing", {}).get("task_id") == task_id:
        room["playing"]["cut"] = True
    if not receipt and not brief and payload.get("feedback"):
        text = speech.apply_feedback(text, payload["feedback"])
    _queue(room, voice, operator, row["conversation_id"], text, task_id=task_id, receipt=receipt,
           priority=row["priority"], brief=brief)
    tx.put(_key(voice["room"]), room)
    return True


def speaking(tx, row) -> bool:
    """An active operator also holds text delivery to the explicitly linked channel."""
    payload = row["payload"]
    voice = payload.get("voice") or tx.get("linked:" + str(row.get("conversation_id")))
    if not isinstance(voice, dict):
        return False
    room = _read(tx, voice["room"], time.time())
    return bool(_member(room, voice) and room["talking"])


def beat(voice, *, listening=True, idle=True, utterances=(), progress=None) -> dict:
    """Renew membership and claim at most one turn. A stale process can't renew a replacement."""
    now = time.time()
    with bus.transaction(_key(voice["room"])) as tx:
        room = _read(tx, voice["room"], now)
        member = _member(room, voice)
        if not member:
            return {"expired": True}
        member["until"] = now + LEASE
        session = voice["session"]
        if not listening and room["listener"] == session:
            room["listener"] = None
            room["talking"].clear()
        if listening and not room["listener"]:
            room["listener"] = session
        for uid, utterance in room["talking"].items():
            if utterance["session"] == session and uid in utterances:
                utterance["until"] = now + LEASE
        play = room.get("playing")
        if play and play["session"] == session and progress and progress[0] == play["id"]:
            play.update(spoken=progress[1], unfinished=progress[2])
        if idle and not play and not room["talking"] and room["queue"]:
            first = room["queue"][0]
            if first["session"] == session:
                # Recheck priority at the mouth, not just when the worker sent text.
                held = first["priority"] > bus.LIVE and any(
                    t["priority"] <= bus.LIVE
                    and (t["status"] != "waiting" or t["payload"].get("questions"))
                    for t in tx.open_turns(first["scope"])
                )
                if first["receipt"] and first["task_id"]:
                    task = tx.task(first["task_id"], lock=False)
                    if not task or task["status"] not in ("pending", "claimed", "running", "waiting"):
                        room["queue"].pop(0)
                        held = True
                if not held and not first["receipt"] and first["task_id"]:
                    task = tx.task(first["task_id"], lock=False)
                    if task and not origin.stopped(task) and origin.elsewhere(task, task["payload"]):
                        first["text"] = origin.withheld()["error"]  # The connection changed while it waited.
                if not held:
                    play = room["playing"] = room["queue"].pop(0)
        tx.put(_key(voice["room"]), room)
        return dict(listener=room["listener"] == session, pause=bool(room["talking"]),
                    playing=play if play and play["session"] == session else None)


def speech_start(voice, operator, utterance):
    with bus.transaction(_key(voice["room"])) as tx:
        room = _read(tx, voice["room"], time.time())
        if room["listener"] != voice["session"]:
            return False
        room["talking"][str(utterance)] = dict(operator=operator, session=voice["session"], until=time.time() + LEASE)
        tx.put(_key(voice["room"]), room)
        return True


def speech_end(voice, utterance):
    with bus.transaction(_key(voice["room"])) as tx:
        room = _read(tx, voice["room"], time.time())
        if room["listener"] == voice["session"]:
            room["talking"].pop(str(utterance), None)
            tx.put(_key(voice["room"]), room)


def stop(voice, targets):
    """Quiet the selected mouths in this room. No task gets cancelled."""
    stop_in_room(voice["room"], targets, listener=voice)


def stop_in_room(room_id, targets, *, listener=None):
    """Text uses the human's current voice channel; speech must come from the live listener."""
    with bus.transaction(_key(room_id)) as tx:
        now = time.time()
        room = _read(tx, room_id, now)
        if not room["members"] or (listener and room["listener"] != listener["session"]):
            return
        names = targets or set(room["members"])
        for name, member in room["members"].items():
            if name in names:
                member["stop"] = now
        room["queue"] = [q for q in room["queue"] if q["agent"] not in names]
        if room.get("playing", {}).get("agent") in names:
            room["playing"]["cut"] = True
        tx.put(_key(room_id), room)


def _echo(text, last):
    # Recognize a complete played phrase. Never discard a command plus a new question.
    words = re.findall(r"\w+", text.casefold())
    said = re.findall(r"\w+", last.casefold())
    if len(words) < 3:
        return bool(words) and words == said
    return any(said[i:i + len(words)] == words for i in range(len(said) - len(words) + 1))


def listening_state(voice, text):
    """Check echo before interpreting a command, even if a different bot is speaking."""
    with bus.transaction() as tx:
        now = time.time()
        room = _read(tx, voice["room"], now)
        if room["listener"] != voice["session"]:
            return None
        playing = room.get("playing")
        if playing and _echo(text, playing["text"]):
            return None
        if now - room.get("last_at", 0) < 1.5 and _echo(text, room.get("last", "")):
            return None
        return tuple(room["members"]), bool(playing)


def route(voice, operator, text, called=(), *, lead=None, copies=None):
    """A direct address changes speaker. 'Have Roma ...' retains the owner."""
    now = time.time()
    with bus.transaction(_key(voice["room"])) as tx:
        room = _read(tx, voice["room"], now)
        if room["listener"] != voice["session"]:
            return None
        playing = room.get("playing")
        if playing and _echo(text, playing["text"]):
            return None
        if now - room.get("last_at", 0) < 1.5 and _echo(text, room.get("last", "")):
            return None
        members = room["members"]
        target = called[0] if called else room["speakers"].get(operator)
        if target not in members:
            target = lead if lead in members else min(members, key=lambda n: members[n]["since"])
        member = members[target]
        link = dict(room=voice["room"], session=member["session"], agent=target)
        channel = _destination(member, operator, voice["room"])
        if copies:
            _copies(room, operator, channel, copies, speaker=link)
            tx.put(_key(voice["room"]), room)
            return None
        room["speakers"][operator] = target
        tx.put(_key(voice["room"]), room)
        tx.put(f"linked:discord:{channel}:-:{operator}", link)
        return link, channel, tuple(members)


def valid(tx, voice, operator, channel):
    """Fence the gap between choosing a speaker and registering the finished turn."""
    room = _read(tx, voice["room"], time.time(), lock=True)
    if voice.get("listener") and room["listener"] != voice["listener"]:
        return False
    member = _member(room, voice)
    return bool(member and channel == _destination(member, operator, voice["room"]))


def transfer(tx, row, target):
    """A transfer can change speakers, not invitations, operator identities or text channels."""
    voice = row["payload"].get("voice")
    if not isinstance(voice, dict):
        return None
    room = _read(tx, voice["room"], time.time(), lock=True)
    current = _member(room, voice)
    recipient = room["members"].get(target)
    operator = row["payload"]["operator_id"]
    asked = bus.timestamp(row["created_at"])
    if (not current or not recipient or recipient["since"] > asked
            or max(current["stop"], recipient["stop"]) >= asked):
        return None
    channel = _destination(recipient, operator, voice["room"])
    if row["slack_channel"] != channel:
        return None
    link = dict(room=voice["room"], agent=target, session=recipient["session"])
    room["speakers"][operator] = target
    tx.put(_key(voice["room"]), room)
    tx.put(f"linked:discord:{channel}:-:{operator}", link)
    return link


def awaiting_speech(tx, scope, voice):
    """The microphone can have more unanswered turns than the text history retains."""
    voice = voice or tx.get("linked:" + scope)
    if not isinstance(voice, dict):
        return set()
    room = _read(tx, voice["room"], time.time())
    return {item["task_id"] for item in [room.get("playing"), *room["queue"]]
            if item and item["scope"] == scope and not item.get("cut") and not item["receipt"]}


def interrupt(tx, voice, scope):
    """Cut only for a genuine new turn, after echo and pending repeats were ruled out."""
    room = _read(tx, voice["room"], time.time(), lock=True)
    if _member(room, voice) and room.get("playing"):
        item = room["playing"]
        item["cut"] = True
        # The owner may start processing before Discord's player reports the final frame.
        # Snapshot the last complete sentence; played() will reconcile it on shutdown.
        if not item["receipt"] and item["scope"] == scope:
            old = tx.task(item["task_id"])
            if old and old["result"]:
                old["result"].update(spoken=item.get("spoken", ""), unfinished=item.get("unfinished", item["text"]))
                tx.save(old)
        tx.put(_key(voice["room"]), room)


def played(voice, item, spoken, unfinished=""):
    """Save only sentences actually played. This never changes another invitation's floor."""
    with bus.transaction(item["scope"]) as tx:
        room = _read(tx, voice["room"], time.time(), lock=True)
        if room.get("playing", {}).get("id") == item["id"]:
            room.pop("playing")
            room.update(last=spoken, last_at=time.time())
            tx.put(_key(voice["room"]), room)
        if item["receipt"]:
            return
        row = tx.task(item["task_id"])
        if row and row["result"] and row["payload"].get("voice") == voice:
            row["result"].update(spoken=spoken, unfinished=unfinished)
            tx.save(row)
            tx.event(row["id"], row["target_agent"], "interrupted" if unfinished else "spoken", {})
