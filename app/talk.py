"""A spoken turn is text in, text out. Discord and a later phone call both call this.

The ear (app/ear.py) and the mouth (app/voice.py) stay outside. Reed still thinks
with the same brain he uses in chat.
"""

from __future__ import annotations

import asyncio
import re

_ENTER = re.compile(r"\b(training mode|role[\s-]?play(?:ing)?)\b", re.I)
_LEAVE = re.compile(r"\b(?:stop|out of|leave|exit|done(?: with)?) (?:training|role[\s-]?play(?:ing)?)\b", re.I)
_ABOUT_TRAINING = re.compile(r"\b(?:don['’]?t|do not|without|explain|what is|what['’]s|how does|tell me about)\b", re.I)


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
    leave = _LEAVE.search(text)
    if leave and not _ABOUT_TRAINING.search(text, 0, leave.start()):
        return False, "operator"
    enter = _ENTER.search(text)
    if not training and enter and not _ABOUT_TRAINING.search(text, 0, enter.start()):
        return True, "operator"
    if training:
        return True, "training"
    return False, "operator"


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
    calls: list | None = None,
    stop=None,
):
    """Sentences as the model writes them. The mouth starts on the first one.

    Operator turns can look something up or run a skill before the next sentence.
    Training and a seller call stay a straight reply.
    """
    from . import spend
    from .llm import LLMError, aiter_text
    from .registry import load_agents
    from .runner import iter_operator_voice, voice_messages

    agent = (await asyncio.to_thread(load_agents)).get(agent_name)
    said = (heard or "").strip()
    if agent is None or not said:
        return
    if mode == "training":
        from .runner import heard_for_voice
        from .scope import question as scope_question

        steer = scope_question(heard_for_voice(said))
        if steer:
            yield steer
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
            print(f"[talk] operator voice failed: {type(exc).__name__}", flush=True)
            if buf.strip():
                yield buf.strip()
            return
        return
    if mode not in ("training", "seller"):
        raise ValueError("Unknown call mode")
    system, messages = await asyncio.to_thread(
        voice_messages, agent, said, channel_id, mode=mode, practice=practice, talk=talk
    )

    def capture(outcome):
        if calls is not None:
            calls.extend(spend.attempts(outcome, agent.name))

    buf = ""
    emitted = False
    try:
        async for delta in aiter_text(agent.model_spec, system=system, messages=messages, max_tokens=180, on_response=capture):
            buf += delta
            ready, buf = _sentences(buf, final=False)
            for sentence in ready:
                emitted = True
                yield sentence
        ready, buf = _sentences(buf, final=True)
        for sentence in ready:
            yield sentence
    except Exception as exc:
        # Never promote a practice or seller turn to an operator task on failure.
        if isinstance(exc, LLMError):
            capture(exc)
        print(f"[talk] stream failed: {type(exc).__name__}", flush=True)
        if buf.strip():
            yield buf.strip()
        elif not emitted:
            yield "I missed that. Could you repeat it?"
