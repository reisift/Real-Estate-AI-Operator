"""Find one DataSift record and post the breakdown on its message board.

API key only. Reads and writes go through the published CRM routes.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://apiv2.reisift.io"
UUID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def _key() -> str:
    key = (os.environ.get("DATASIFT_API_KEY") or os.environ.get("REISIFT_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("DATASIFT_API_KEY is not set.")
    return key


def _request(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {
        "authorization": "Api-Key " + _key(),
        "accept": "application/json",
    }
    if data is not None:
        headers["content-type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"DataSift HTTP {exc.code} on {path}: {detail}") from exc


def find_record(address: str) -> str:
    address = address.strip()
    if UUID.match(address):
        return address
    query = urllib.parse.urlencode({"address": address})
    payload = _request("GET", f"/api/internal/property/autocomplete/?{query}")
    hits = [row for row in (payload.get("results") or payload.get("data") or []) if isinstance(row, dict)]
    hits = [row for row in hits if row.get("uuid")]
    if len(hits) == 1:
        return str(hits[0]["uuid"])
    if hits:
        raise RuntimeError(f"More than one record matches '{address}'. Send the record uuid.")
    raise RuntimeError(f"No record in the account matches '{address}'.")


def post_note(record: str, message: str) -> None:
    _request("POST", f"/api/internal/property/{record}/message/", {"message": message})
