"""What each county list passes out.

The lists are county_lists.md. A list only names a tag, a board line, or a
field when that list needs it. Shared is on every list. pack() is what a
county script calls once the row has its columns. It returns the tags, the
message board, and the custom-field values for that list.

Calling pack twice does not repeat a tag or a board line.
"""

from __future__ import annotations

from pathlib import Path


def pack(list_name: str, row: dict, county: Path | None = None) -> dict:
    """tags, board, and fields for this list. Shared is always included."""
    from niche_fields import CORE, load, load_for

    spec = load_for(county) if county is not None else load(CORE)
    name = list_name or str(row.get("Lists") or "")
    return {
        "tags": _tags(spec, name, row),
        "board": _board(spec, name, row),
        "fields": _fields(spec, name, row),
    }


def _tags(spec, name: str, row: dict) -> list[str]:
    found = [part.strip() for part in str(row.get("Tags") or "").split(",") if part.strip()]
    have = {tag.casefold() for tag in found}
    for tag in spec.tags_for(name):
        if tag.casefold() in have:
            continue
        found.append(tag)
        have.add(tag.casefold())
    return found


def _board(spec, name: str, row: dict) -> str:
    lines = []
    for label, column in spec.board_for(name):
        raw = row.get(column)
        if raw is None or str(raw).strip() == "":
            continue
        lines.append(f"{label}: {str(raw).strip()}")
    have = set(lines)
    prose = [
        line for line in str(row.get("Notes") or "").splitlines()
        if line.strip() and line.strip() not in have
    ]
    return "\n".join(lines + prose)[:2000]


def _fields(spec, name: str, row: dict) -> dict[str, str]:
    values = {}
    for column, label in spec.columns(name).items():
        raw = row.get(column)
        if raw is None or str(raw).strip() == "":
            continue
        values[label] = str(raw).strip()
    return values
