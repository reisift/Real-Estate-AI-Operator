"""Research stages. No provider calls until each integration is reviewed."""
from __future__ import annotations

STAGES = (
    ("county", "County documents for this address. Not filled in yet."),
    ("obituary", "Obituary search for the person on the record. Not filled in yet."),
    ("person", "Search that person on the files already pulled. Not filled in yet."),
    ("relatives", "Relatives and the other names those files give. Not filled in yet."),
)


def open_stages() -> list[dict]:
    return [{"name": name, "status": "open", "detail": detail} for name, detail in STAGES]
