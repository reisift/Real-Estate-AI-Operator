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


_FENCE = re.compile(r"`{3,}|~{3,}")
_QUOTE_LINE = re.compile(r"\s*(?:>|&gt;)", re.I)
_ALL_AFTER = re.compile(r"\s*(?:>|&gt;){3}", re.I)


def _blank(piece: str) -> str:
    return re.sub(r"[^\r\n]", " ", piece)


def _unfenced(text: str) -> tuple[str, str]:
    """(the text with ">" lines and code blocks blanked in place, the fence still open at its end)."""
    out, fence, maybe, at = [], "", "", 0
    for line in text.splitlines(keepends=True):
        if not fence and _QUOTE_LINE.match(line):
            if _ALL_AFTER.match(line):
                out.append(_blank(text[at:]))
                return "".join(out), ">>>"
            marks = _FENCE.findall(line)
            if len(marks) % 2:
                maybe = "" if maybe else marks[-1][0]
            out.append(_blank(line))
            at += len(line)
            continue
        kept, start = [], 0
        for mark in _FENCE.finditer(line):
            kind = mark[0][0]
            if (fence or maybe) and kind != (fence or maybe):
                continue
            piece = line[start:mark.start()]
            kept += [_blank(piece) if fence or maybe else piece, _blank(mark[0])]
            if maybe:
                maybe = ""
            else:
                fence = "" if fence else kind
            start = mark.end()
        piece = line[start:]
        kept.append(_blank(piece) if fence or maybe else piece)
        out.append("".join(kept))
        at += len(line)
    return "".join(out), fence or maybe


def masked(text: str | None, keep=None) -> str:
    """The same text, same length, with everything quoted blanked: ">" lines, code blocks and quotation marks.
    `keep(inside)` lets a quoted name stay."""
    text = str(text or "")
    if not re.search(r"""[>`~"“”„«'‘’]|&gt;""", text, re.I):
        return text
    kept, _ = _unfenced(text)

    def swap(found: re.Match) -> str:
        inside = _inside(found)
        if inside and keep and keep(inside):
            at = found[0].index(inside)
            return _blank(found[0][:at]) + inside + _blank(found[0][at + len(inside):])
        return _blank(found[0])

    return _EXAMPLE.sub(swap, kept)


def sealed(text: str) -> str:
    """One message with any quote it leaves open closed, so it can't take in the message after it."""
    text = str(text or "")
    if not re.search(r"""[>`~"“”„'‘’]|&gt;""", text, re.I):
        return text
    kept, fence = _unfenced(text)
    if fence == ">>>":
        lines = text.splitlines()
        at = next(n for n, line in enumerate(lines) if _ALL_AFTER.match(line))
        text = "\n".join([*lines[:at], *("> " + re.sub(r"^(?:\s|>|&gt;)+", "", line, flags=re.I) for line in lines[at:])])
    elif fence:
        text += "\n" + fence * 3
    kept, _ = _unfenced(text)
    for found in reversed(list(_EXAMPLE.finditer(kept))):
        if found[4] is not None or found[6] is not None:
            end = found.start() + len(found[0].rstrip())
            text = text[:end] + ('"' if found[4] is not None else "'") + text[end:]
    return text


def joined(*parts) -> str:
    """Separate messages read as one. A quote left open in one stays inside it."""
    parts = [str(p) for p in parts if p]
    return "\n".join([*map(sealed, parts[:-1]), *parts[-1:]])


def closed(text: str) -> str:
    """The same message with a quote that runs to its end closed there, so it can't take in the next one."""
    own, quoted, runs_on = _split(text)
    if not runs_on:
        return text
    lines = [line.replace("```", " ") for line in quoted if line.strip()]
    cited_lines = ["> " + _marks(line).lstrip("> ") for line in lines if _marks(line).startswith(">")]
    block = [line for line in lines if not _marks(line).startswith(">")]
    return "\n".join([*(line for line in own if line.strip()), *cited_lines, *(["```", *block, "```"] if block else [])])
