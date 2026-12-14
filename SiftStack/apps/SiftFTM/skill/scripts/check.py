"""Ask a SiftFTM app to look at one Dropbox folder. One request. No timer.

Reads SIFTFTM_URL and SIFTFTM_API_KEY from the environment, or from .env in the
skill folder. Prints JSON. Does not print the key.

    python scripts/check.py --county Knox --list Probate
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def load_env() -> None:
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def check(county: str, list_name: str) -> dict:
    load_env()
    base = os.environ.get("SIFTFTM_URL", "").strip().rstrip("/")
    key = os.environ.get("SIFTFTM_API_KEY", "").strip()
    if not base:
        return {"ok": False, "error": "SIFTFTM_URL is not set"}
    if not key:
        return {"ok": False, "error": "SIFTFTM_API_KEY is not set"}
    payload = json.dumps({"county": county, "list": list_name}).encode()
    req = urllib.request.Request(
        base + "/api/inbox/check",
        data=payload,
        headers={"content-type": "application/json", "authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            body = json.loads(res.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        try:
            parsed = json.loads(detail)
            message = str(parsed.get("error") or detail)
        except json.JSONDecodeError:
            message = detail.strip() or exc.reason
        return {"ok": False, "status": exc.code, "error": message}
    except urllib.error.URLError as exc:
        return {"ok": False, "error": f"SiftFTM did not answer: {exc.reason}"}
    files = body.get("files") or []
    return {
        "ok": True,
        "folder": body.get("folder") or "",
        "count": len(files),
        "files": [{"name": row.get("name") or "", "size": row.get("size") or 0} for row in files],
        "note": body.get("note") or "",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--county", required=True)
    parser.add_argument("--list", required=True)
    args = parser.parse_args()
    result = check(args.county, args.list)
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
