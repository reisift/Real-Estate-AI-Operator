"""What the operator wrote themselves, apart from what they quoted or pasted.

Anything that reads a message for consent, a name, a code or who should answer goes through own_words, so an example
in a quote never counts as the operator saying it."""
from __future__ import annotations

import re


def _marks(line: str) -> str:
    return line.replace("&gt;", ">").lstrip()  # Slack sends ">" escaped.


def _split(text: str) -> tuple[list[str], list[str], bool]:
    """(their own lines, the quoted ones, whether a quote runs to the end). A quote is a ">" line, everything after
    ">>>", or a code block, closed or not. A ``` in a ">" line may or may not open a block, so what follows is theirs
    only if it's outside either way."""
    own, quoted, block, maybe = [], [], False, False
    lines = text.splitlines()
    for n, line in enumerate(lines):
        if not (block and maybe) and _marks(line).startswith(">"):
            if _marks(line).startswith(">>>"):
                return own, quoted + lines[n:], True
            quoted.append(line)
            if line.count("```") % 2:
                block, maybe = False, not maybe
            continue
        kept = []
        for k, piece in enumerate(line.split("```")):
            block, maybe = block ^ (k > 0), maybe ^ (k > 0)
            (quoted if block or maybe else kept).append(piece)
        own.append(" ".join(kept))
    return own, quoted, block or maybe


def own_words(text: str | None) -> str:
    """Their message without the quotes in it, or "" when it's all quoted."""
    return "\n".join(line for line in _split(str(text or ""))[0] if line.strip()).strip()


def unmarked(text: str) -> str:
    """The same without anything in `single backticks`. A name or a code can be written that way, but a yes can't."""
    return re.sub(r"`[^`]*`", " ", text)


def doubts(text: str | None) -> str:
    """What to look for a no in. Only ">" lines are left out: a "no" after ">>>" or in a code block may be their own."""
    return "\n".join(line for line in str(text or "").splitlines() if not _marks(line).startswith(">"))


def repeats(text: str, said: str) -> bool:
    """They quoted a line of what was said."""
    def plain(line: str) -> str:
        return " ".join(re.findall(r"[^\W_]+", line.casefold()))

    lines = (plain(line.replace("&gt;", ">")) for line in _split(text)[1])
    return any(len(line.split()) > 2 and f" {line} " in f" {plain(said)} " for line in lines)


def closed(text: str) -> str:
    """The same message with a quote that runs to its end closed there, so it can't take in the next one."""
    own, quoted, runs_on = _split(text)
    if not runs_on:
        return text
    lines = [line.replace("```", " ") for line in quoted if line.strip()]
    cited = ["> " + _marks(line).lstrip("> ") for line in lines if _marks(line).startswith(">")]
    block = [line for line in lines if not _marks(line).startswith(">")]
    return "\n".join([*(line for line in own if line.strip()), *cited, *(["```", *block, "```"] if block else [])])
