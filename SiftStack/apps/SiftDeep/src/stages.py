"""The deep-prospect chain for one address already in a DataSift account.

County documents, obituaries, the person on those files, then relatives.
Each stage returns a short section for the message board. The reads are not
filled in yet. The queue and the writeback are.
"""

from __future__ import annotations

STAGES = (
    ("county", "County documents for this address. Not filled in yet."),
    ("obituary", "Obituary search for the person on the record. Not filled in yet."),
    ("person", "Search that person on the files already pulled. Not filled in yet."),
    ("relatives", "Relatives and the other names those files give. Not filled in yet."),
)


def open_stages() -> list[dict]:
    return [{"name": name, "status": "open", "detail": detail} for name, detail in STAGES]


def breakdown(address: str, record: str, stages: list[dict], files: list[dict]) -> str:
    lines = [
        "Deep prospect",
        f"Address: {address}",
        f"Record: {record}",
        "",
    ]
    for stage in stages:
        lines.append(f"{stage['name']}: {stage['detail']}")
    lines.append("")
    if not files:
        lines.append("Files: none")
    else:
        lines.append("Files:")
        for item in files:
            where = item.get("dropbox") or "not in Dropbox"
            lines.append(f"- {item.get('name') or 'file'} ({where})")
        lines.append("A generated PDF can sit in Dropbox. It also belongs on this record.")
        lines.append("No published file route is wired yet, so the file is named here and not attached.")
    return "\n".join(lines)
