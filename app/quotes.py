"""What the operator wrote themselves, apart from what they quoted or pasted.

Anything that reads a message for consent, a request, a name, a code or who should answer goes through own_words or
pieces, so an example in a quote never counts as the operator saying it. A quote can still show which question they
mean: mismatch says when it isn't the one a yes would answer."""
from __future__ import annotations

import html
import re

_CUT = "\0"  # Where a quote interrupted their own words.
_PLAIN = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "\xa0": " "})
_SPEAKER = re.compile(r"^[\s>]*[*_]*\w+[*_]*:[*_]*\s+")
# Something in quotation marks. A mark opens before a word and closes after one, so don't, the sellers' and 12" aren't quotes,
# and neither are '90s and 'em. One that never closes runs to the end of its line.
_OPENS, _ENDS = r"(?<![^\s(\[{:,;>*_—–-])", r"(?![^\W_])"
_EXAMPLE = re.compile(
    rf"""`([^`\n]*)`|«([^»]*)»"""
    rf"""|{_OPENS}["“”„](?=\S)(?:([^"“”]*)(?<=\S)["“”]{_ENDS}|([^"“”\n]*))"""
    rf"""|{_OPENS}['‘’](?=\S)(?!\d0s\b|(?:em|til|cause|bout|n)\b)(?:(.*?)(?<=\S)['’]{_ENDS}|([^\n]*))""", re.S | re.I)


def _marks(line: str) -> str:
    return line.replace("&gt;", ">").lstrip()  # Slack sends ">" escaped.


def _read(text: str) -> tuple[list[str], list[str], bool]:
    """(their own lines, the quoted ones, whether a quote runs to the end). A quote is a ">" line, everything after
    ">>>", or a code block, closed or not. A ``` in a ">" line may or may not open a block, so what follows is theirs
    only if it's outside either way."""
    own, quoted, block, maybe = [], [], False, False
    lines = text.replace(_CUT, " ").splitlines()
    for n, line in enumerate(lines):
        if not (block and maybe) and _marks(line).startswith(">"):
            if _marks(line).startswith(">>>"):
                return own, quoted + lines[n:], True
            quoted.append(line)
            own.append(_CUT)
            if line.count("```") % 2:
                block, maybe = False, not maybe
            continue
        kept, cut = [], False
        for k, piece in enumerate(line.split("```")):
            block, maybe = block ^ (k > 0), maybe ^ (k > 0)
            if block or maybe:
                quoted.append(piece)
                cut = True
            else:
                kept.append(piece)
        own += [_CUT.join(kept), _CUT] if cut else [_CUT.join(kept)]
    return own, quoted, block or maybe


def _split(text: str) -> tuple[list[str], list[str], bool]:
    own, quoted, runs_on = _read(text)
    return [line.replace(_CUT, " ") for line in own if line != _CUT], quoted, runs_on


def own_words(text: str | None) -> str:
    """Their message without the quotes in it, or "" when it's all quoted."""
    return "\n".join(line for line in _split(str(text or ""))[0] if line.strip()).strip()


def pieces(text: str | None) -> list[str]:
    """Their own words, split wherever a quote came between them. A request or an address has to be whole in one."""
    return [piece.strip() for piece in "\n".join(_read(str(text or ""))[0]).split(_CUT) if piece.strip()]


def cited(text: str | None) -> list[str]:
    """The quoted lines that say something."""
    return [line for line in _split(str(text or ""))[1] if re.search(r"[^\W_]", line)]


def unmarked(text: str) -> str:
    """The same without anything in `single backticks`. A name or a code can be written that way, but a yes can't."""
    return re.sub(r"`[^`]*`", " ", text)


def _inside(found: re.Match) -> str:
    return next(group for group in found.groups() if group is not None)


def marked(text: str) -> list[str]:
    """Each thing written "in quotation marks", in any style."""
    return [_inside(found) for found in _EXAMPLE.finditer(text)]


def without_examples(text: str, keep=None) -> str:
    """The same without anything "in quotation marks". It can't ask for something or allow it. `keep(before, inside,
    after)` says when it's only a name, like the address in: Underwrite "12 Oak St"."""
    def swap(found: re.Match) -> str:
        return found[0] if keep and keep(text[:found.start()], _inside(found), text[found.end():]) else " "

    return _EXAMPLE.sub(swap, text)


def doubts(text: str | None, posted=()) -> str:
    """What to look for a no in. A "no" after ">>>" or in a code block may be their own, so only ">" lines are left out,
    and pasted lines that are word for word from a message we posted."""
    text = str(text or "")
    own = {line.strip() for line in _split(text)[0]}

    def ours(line: str) -> bool:
        line = line.replace("```", " ").strip()
        return line not in own and any(says(line, said) for said in posted)

    return "\n".join(line for line in text.splitlines() if not _marks(line).startswith(">") and not ours(line))


def repeats(text: str, said: str) -> bool:
    """They quoted a line of what was said."""
    def plain(line: str) -> str:
        return " ".join(re.findall(r"[^\W_]+", line.casefold()))

    lines = (plain(line.replace("&gt;", ">")) for line in _split(text)[1])
    return any(len(line.split()) > 2 and f" {line} " in f" {plain(said)} " for line in lines)


def _plain(text: str) -> str:
    """One way of writing a line: no quote or style marks, one space, lower case. Every other symbol stays."""
    text = html.unescape(text).translate(_PLAIN).replace("```", " ")
    text = re.sub(r"(?m)^[\s>]+", "", text)
    text = re.sub(r"(?<![^\W_])[*_~`]+|[*_~`]+(?![^\W_])", "", text)
    return " ".join(text.casefold().split())


def says(line: str, said: str) -> bool:
    """The whole line is in what was said, word for word. "Run 5" isn't in "Run 5,000", or "C" in "C++"."""
    line = _plain(line)
    line = re.sub(r"[\s.,;:!?…]+$", "", re.sub(r"^(?:[-•]|\d+[.)])\s+", "", line))
    whole = rf"(?:^|(?<=[\s(\"'\[])){re.escape(line)}(?=$|\s|[.,;:!?…)\"'\]]+(?:\s|$))"
    return bool(line) and re.search(whole, _plain(said)) is not None


def mismatch(text: str | None, asked: str, others=(), generic=None) -> bool:
    """They quoted something, and it isn't what they were asked, or it's just as much another question they were asked.
    A yes under it can't be moved to this one. `generic` says when a line only means "this", like "the plan". Copied
    from another question, it means that one."""
    lines = [line for line in cited(text)
             if not (generic and generic(_plain(line)) and not any(says(line, other) for other in others))]

    def quotes_from(said: str) -> bool:
        # A pasted message can carry who said it in front.
        return all(says(line, said) or says(_SPEAKER.sub("", html.unescape(line)), said) for line in lines)

    return bool(lines) and (not quotes_from(asked) or any(quotes_from(other) for other in others))


def closed(text: str) -> str:
    """The same message with a quote that runs to its end closed there, so it can't take in the next one."""
    own, quoted, runs_on = _split(text)
    if not runs_on:
        return text
    lines = [line.replace("```", " ") for line in quoted if line.strip()]
    cited_lines = ["> " + _marks(line).lstrip("> ") for line in lines if _marks(line).startswith(">")]
    block = [line for line in lines if not _marks(line).startswith(">")]
    return "\n".join([*(line for line in own if line.strip()), *cited_lines, *(["```", *block, "```"] if block else [])])
