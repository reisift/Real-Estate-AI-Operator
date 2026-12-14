"""Tags, message board, and custom fields for every county's lists.

The lists live in county_lists.md, next to this file. One section per list.
Each section names the tags that list wears, the message-board lines (one
fact per line), and the custom fields. The Shared section is included in
every list. A county's <county>_fields.md only adds a tag, a line, or a
field that is true of that county. load_for reads the shared lists, then
that file.

This module creates a missing group, then any field the account does not
already have. A field label is account-wide, so a label that exists is not
created again.

Beds, baths, lot size, and the other core details do not belong in the file.
DataSift fills those when the property is added.
"""

from __future__ import annotations

from pathlib import Path

TYPES = {"text", "text_input", "url", "boolean", "number", "phone", "money", "date", "select", "multiselect"}
CORE = Path(__file__).resolve().with_name("county_lists.md")


def fields_name(county: str) -> str:
    return f"{county}_fields.md"


def fields_path(county: Path) -> Path:
    return county / fields_name(county.name)


class FieldMap:
    def __init__(self, shared: tuple, lists: dict[str, tuple], tags: dict[str, tuple], board: dict[str, tuple]):
        self.shared = shared
        self.lists = lists
        self.tags = tags
        self.board = board

    def _match(self, name: str, store: dict):
        want = name.strip().casefold()
        for title, rows in store.items():
            if title.casefold() == want:
                return rows
        return ()

    def for_list(self, name: str) -> tuple:
        """(column, field, type) for this list, Shared included."""
        return self._match("Shared", {"Shared": self.shared}) + self._match(name, self.lists)

    def columns(self, name: str) -> dict[str, str]:
        return {column: field for column, field, _kind in self.for_list(name) if column}

    def tags_for(self, name: str) -> tuple:
        return self._match("Shared", self.tags) + self._match(name, self.tags)

    def board_for(self, name: str) -> tuple:
        """(line label, column) for this list, Shared included."""
        return self._match("Shared", self.board) + self._match(name, self.board)


def load_for(county: Path) -> FieldMap:
    """The lists every county uses, plus that county's own file when it has one."""
    spec = load(CORE)
    extra = fields_path(county)
    if extra.is_file():
        spec = merge(spec, load(extra))
    return spec


def merge(base: FieldMap, extra: FieldMap) -> FieldMap:
    """Add the county's tags, board lines, and fields onto the shared lists."""
    shared = list(base.shared)
    _extend(shared, extra.shared, lambda row: row[1].casefold())
    lists = {name: list(rows) for name, rows in base.lists.items()}
    tags = {name: list(rows) for name, rows in base.tags.items()}
    board = {name: list(rows) for name, rows in base.board.items()}
    for name, rows in extra.lists.items():
        key = _key(lists, name)
        lists.setdefault(key, [])
        _extend(lists[key], rows, lambda row: row[1].casefold())
    for name, rows in extra.tags.items():
        key = _key(tags, name)
        tags.setdefault(key, [])
        _extend(tags[key], rows, lambda tag: tag.casefold())
    for name, rows in extra.board.items():
        key = _key(board, name)
        board.setdefault(key, [])
        _extend(board[key], rows, lambda pair: (pair[0].casefold(), pair[1].casefold()))
    return FieldMap(
        tuple(shared),
        {name: tuple(rows) for name, rows in lists.items()},
        {name: tuple(rows) for name, rows in tags.items()},
        {name: tuple(rows) for name, rows in board.items()},
    )


def _key(store: dict, name: str) -> str:
    want = name.casefold()
    for title in store:
        if title.casefold() == want:
            return title
    return name


def _extend(base: list, extra, key) -> None:
    seen = {key(item) for item in base}
    for item in extra:
        mark = key(item)
        if mark in seen:
            continue
        base.append(item)
        seen.add(mark)


def load(path: Path) -> FieldMap:
    text = path.read_text(encoding="utf-8")
    shared: list[tuple] = []
    lists: dict[str, list[tuple]] = {}
    tags: dict[str, list[str]] = {}
    board: dict[str, list[tuple]] = {}
    section = ""
    on_board = False
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            on_board = False
            if section.casefold() != "shared":
                lists.setdefault(section, [])
            tags.setdefault(section, [])
            board.setdefault(section, [])
            continue
        if not section:
            continue
        stripped = line.strip()
        if stripped.lower().startswith("tags:"):
            on_board = False
            tags[section].extend(part.strip() for part in stripped.split(":", 1)[1].split(",") if part.strip())
            continue
        if stripped.lower() == "board:":
            on_board = True
            continue
        if on_board:
            pair = _pair(line)
            if pair is not None:
                board[section].append(pair)
                continue
            if _row(line) is not None or (stripped and not stripped.startswith("|")):
                on_board = False
            else:
                continue
        row = _row(line)
        if row is None:
            continue
        on_board = False
        if section.casefold() == "shared":
            shared.append(row)
        else:
            lists[section].append(row)
    return FieldMap(
        tuple(shared),
        {name: tuple(rows) for name, rows in lists.items()},
        {name: tuple(rows) for name, rows in tags.items()},
        {name: tuple(rows) for name, rows in board.items()},
    )


def _pair(line: str) -> tuple | None:
    """A message-board line: the label posted, and the column that fills it."""
    if not line.startswith("|"):
        return None
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    if len(cells) != 2:
        return None
    label, column = cells
    if not label or not column or label.casefold() in {"line", "label"} or set(label) <= {"-", ":"}:
        return None
    return label, column


def _row(line: str) -> tuple | None:
    if not line.startswith("|"):
        return None
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    if len(cells) != 3:
        return None
    column, field, kind = cells
    if not field or field.casefold() == "field" or set(field) <= {"-", ":"}:
        return None
    kind = kind.casefold()
    if kind not in TYPES:
        raise ValueError(f"{field}: {kind or 'blank'} is not a custom field type")
    return column, field, kind


def ensure(client, spec: FieldMap, list_name: str, *, commit: bool) -> None:
    """Create this list's group, then any of its fields the account does not have."""
    name = list_name.strip()
    if not name:
        return
    group_id = _group_id(client, name)
    if group_id is None:
        made = client.create_custom_field_group(name, commit=commit)
        print(f"FIELD GROUP {name}: {'created' if commit else 'preview'}")
        if commit:
            result = made.get("result") if isinstance(made, dict) else None
            group_id = (result or {}).get("id") if isinstance(result, dict) else None
            if group_id is None:
                group_id = _group_id(client, name)
    have = {str(row.get("label") or "").casefold() for row in client.custom_fields()}
    for _column, label, kind in spec.for_list(name):
        if label.casefold() in have:
            continue
        client.create_custom_field(label, kind, group_id=group_id, commit=commit)
        print(f"FIELD {name} / {label}: {'created' if commit else 'preview'}")
        have.add(label.casefold())


def _group_id(client, name: str):
    want = name.casefold()
    for row in client.custom_field_groups():
        if str(row.get("label") or "").casefold() == want:
            return row.get("id")
    return None
