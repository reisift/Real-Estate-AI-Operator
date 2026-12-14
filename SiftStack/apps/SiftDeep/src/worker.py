"""Take the oldest waiting address, run the chain, put the breakdown on the job.

    python src/worker.py
    python src/worker.py --commit
    python src/worker.py --drain

Without --commit the note is stored on the job and not posted to DataSift.
--drain keeps claiming until the queue is empty. Still one job at a time.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.record import find_record, load_env, post_note
from src.stages import breakdown, open_stages


def _api(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    base = (os.environ.get("SIFTDEEP_URL") or "").rstrip("/")
    key = (os.environ.get("SIFTDEEP_API_KEY") or "").strip()
    if not base:
        raise RuntimeError("SIFTDEEP_URL is not set.")
    if not key:
        raise RuntimeError("SIFTDEEP_API_KEY is not set.")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path,
        data=data,
        headers={"authorization": "Bearer " + key, "content-type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        payload = json.loads(raw) if raw else {}
        return exc.code, payload if isinstance(payload, dict) else {"error": str(payload)}


def run_one(commit: bool) -> dict:
    status, payload = _api("POST", "/api/jobs/claim")
    if status == 409:
        return {"ok": False, "error": payload.get("error") or "A job is already running."}
    if status != 200:
        return {"ok": False, "error": payload.get("error") or f"Claim failed ({status})."}
    job = payload.get("job")
    if not job:
        return {"ok": True, "job": None}

    stages = open_stages()
    files: list[dict] = []
    try:
        record = find_record(job["address"])
    except Exception as exc:
        finish = {
            "status": "failed",
            "stage": "record",
            "detail": str(exc),
            "record": "",
            "note": "",
            "files": files,
        }
        _api("POST", f"/api/jobs/{job['id']}/finish", finish)
        return {"ok": False, "id": job["id"], "error": str(exc)}

    note = breakdown(job["address"], record, stages, files)
    detail = "Breakdown ready."
    if commit:
        post_note(record, note)
        detail = "Breakdown posted on the message board."
    finish = {
        "status": "done",
        "stage": "writeback",
        "detail": detail,
        "record": record,
        "note": note,
        "files": files,
    }
    code, done = _api("POST", f"/api/jobs/{job['id']}/finish", finish)
    if code != 200:
        return {"ok": False, "id": job["id"], "error": done.get("error") or "Could not finish the job."}
    return {"ok": True, "id": job["id"], "record": record, "posted": commit}


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", action="store_true")
    parser.add_argument("--drain", action="store_true")
    args = parser.parse_args()
    last = {"ok": True, "job": None}
    while True:
        last = run_one(args.commit)
        print(json.dumps(last))
        if not args.drain or not last.get("id"):
            break
        if not last.get("ok"):
            break
    return 0 if last.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
