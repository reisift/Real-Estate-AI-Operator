"""What a county folder is allowed to keep.

<county>_county.md is the durable note. <county>_fields.md adds a tag, a
board line, or a field that is true of that county. The lists themselves are
src/county_lists.md. A pull deletes downloads (PDFs, JSON, HTML,
clerk scripts) from the county folder and from that county's output folder.
Learned facts are appended to the county note. They are not saved as a dump.
"""

from __future__ import annotations

from pathlib import Path

KEEP_SUFFIX = {".py"}


def notes_name(county: str) -> str:
    """okaloosa_county.md for the okaloosa folder."""
    return f"{county}_county.md"


def fields_name(county: str) -> str:
    """okaloosa_fields.md for the okaloosa folder. Only what that county adds."""
    return f"{county}_fields.md"


def output_dir(county: Path) -> Path:
    """SiftStack/output/<state>/<county> for a folder at states/<state>/<county>."""
    state, name = county.parent.name, county.name
    return county.parents[4] / "output" / state / name


def clear_downloads(*folders: Path) -> None:
    """Delete brought-down files. Leave <county>_county.md and the Python pulls."""
    for folder in folders:
        if folder is None or not folder.exists():
            continue
        keep = {notes_name(folder.name), fields_name(folder.name)}
        for path in folder.iterdir():
            if not path.is_file():
                continue
            if path.name in keep or path.suffix.lower() in KEEP_SUFFIX:
                continue
            path.unlink()
