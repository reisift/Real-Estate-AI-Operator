"""A spoken turn is text in, text out. Discord and a later phone call both call this.

The ear (app/ear.py) and the mouth (app/voice.py) stay outside. Reed still thinks
with the same brain he uses in chat.
"""

from __future__ import annotations

import re

_ENTER = re.compile(r"\b(training mode|role[\s-]?play(?:ing)?)\b", re.I)
_LEAVE = re.compile(r"\b(stop training|out of training|leave training|done training)\b", re.I)


def conversation_mode(heard: str, training: bool, *, operator_place: bool) -> tuple[bool, str]:
    """(training after this sentence, mode for this sentence).

    operator: talking to the operator. training: the practice call.
    seller: a real caller. That place cannot enter training, so the flag stays off
    and this sentence is still a seller call.
    The sentence that declares training is still the operator talking.
    """
    text = heard or ""
    if not operator_place:
        return False, "seller"
    if _LEAVE.search(text):
        return False, "operator"
    if not training and _ENTER.search(text):
        return True, "operator"
    if training:
        return True, "training"
    return False, "operator"


async def answer(agent_name: str, heard: str, channel_id: str) -> str:
    from .registry import load_agents
    from .runner import run_agent

    agent = load_agents().get(agent_name)
    said = (heard or "").strip()
    if agent is None or not said:
        return ""
    result = await run_agent(
        agent,
        "operator_message",
        {
            "text": "They are speaking out loud. Reply in a few sentences, the way you would say it.\n\n" + said,
            "channel_id": channel_id,
            "room": agent_name,
            "room_kind": "agent",
            "members": [agent_name],
        },
    )
    return (result.reply or result.text or "").strip()


def _sentences(buf: str, *, final: bool) -> tuple[list[str], str]:
    out: list[str] = []
    while buf:
        cut = next((index + 1 for index, char in enumerate(buf) if char in ".?!" and index >= 12), 0)
        if cut == 0:
            if not final and len(buf) <= 140:
                break
            if final:
                cut = len(buf)
            else:
                cut = buf.rfind(" ")
                if cut < 12:
                    break
        piece = buf[:cut].strip()
        buf = buf[cut:].lstrip()
        if not piece:
            break
        out.append(piece)
    return out, buf


async def lines(
    agent_name: str,
    heard: str,
    channel_id: str,
    *,
    mode: str = "operator",
    practice: list | None = None,
    talk: list | None = None,
    attachments: list | None = None,
    stop=None,
):
    """Sentences as the model writes them. The mouth starts on the first one.

    Operator turns can look something up or run a skill before the next sentence.
    Training and a seller call stay a straight reply.
    """
    from .llm import aiter_text
    from .registry import load_agents
    from .runner import iter_operator_voice, voice_messages

    agent = load_agents().get(agent_name)
    said = (heard or "").strip()
    if agent is None or not said:
        return
    if mode == "operator":
        buf = ""
        try:
            async for piece in iter_operator_voice(
                agent,
                said,
                channel_id,
                talk,
                attachments if attachments is not None else [],
                stop=stop,
            ):
                buf += (" " if buf else "") + piece
                ready, buf = _sentences(buf, final=False)
                for sentence in ready:
                    yield sentence
            ready, buf = _sentences(buf, final=True)
            for sentence in ready:
                yield sentence
        except Exception as exc:
            print(f"[talk] operator voice failed: {type(exc).__name__}: {exc}", flush=True)
            if buf.strip():
                yield buf.strip()
            return
        return
    system, messages = voice_messages(
        agent, said, channel_id, mode=mode, practice=practice, talk=talk
    )
    limit = 180 if mode in ("training", "seller") else 360
    buf = ""
    try:
        async for delta in aiter_text(agent.model_spec, system=system, messages=messages, max_tokens=limit):
            buf += delta
            ready, buf = _sentences(buf, final=False)
            for sentence in ready:
                yield sentence
        ready, buf = _sentences(buf, final=True)
        for sentence in ready:
            yield sentence
    except Exception as exc:
        print(f"[talk] stream failed: {type(exc).__name__}: {exc}", flush=True)
        if buf.strip():
            yield buf.strip()
            return
        whole = await answer(agent_name, said, channel_id)
        if whole:
            yield whole
