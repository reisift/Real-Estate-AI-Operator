"""Optional. A county pull does not call this.

Ask the app to look at one Dropbox folder. One request. No timer.

Someone puts photos in county/list and tells an agent. The agent runs this.
The app lists that folder once.

    python src/inbox.py --county Knox --list Probate
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from clients import load_env  # noqa: E402


def check(county: str, list_name: str) -> dict:
    load_env()
    base = os.environ.get("SIFTFTM_URL", "").strip().rstrip("/")
    if not base:
        raise SystemExit("SIFTFTM_URL is not set")
    key = os.environ.get("SIFTFTM_API_KEY", "").strip()
    if not key:
        raise SystemExit("SIFTFTM_API_KEY is not set")
    payload = json.dumps({"county": county, "list": list_name}).encode()
    req = urllib.request.Request(
        base + "/api/inbox/check",
        data=payload,
        headers={"content-type": "application/json", "authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read().decode())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--county", required=True)
    parser.add_argument("--list", required=True)
    args = parser.parse_args()
    found = check(args.county, args.list)
    files = found.get("files") or []
    print(found.get("folder") or "")
    print(f"{len(files)} file(s)")
    for row in files:
        print(row.get("name") or "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
