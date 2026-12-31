"""Single account per deployment. Preserve existing jobs.json and public.jobs."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import RLock
from uuid import uuid4

import httpx
from fastapi import HTTPException


def now():
    return datetime.now(timezone.utc).isoformat()


class Queue:
    def __init__(self, directory: Path):
        self.directory = directory
        self.file = directory / "jobs.json"
        self.lock = RLock()
        self.url = os.getenv("SUPABASE_URL", "").rstrip("/")
        self.key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
        if bool(self.url) != bool(self.key) or self.url and not self.url.startswith("https://"):
            raise RuntimeError("Configure both Supabase settings over HTTPS or leave both empty.")
        self.store = "supabase" if self.url else "local"

    def remote(self, method, params, body=None):
        try:
            res = httpx.request(method, self.url + "/rest/v1/jobs", params=params,
                                headers={"apikey": self.key, "Prefer": "return=representation",
                                         **({"Authorization": "Bearer " + self.key} if self.key.startswith("eyJ") else {})},
                                json=body, timeout=12)
            if res.status_code == 409:
                raise HTTPException(409, "Another worker has claimed a job.")
            res.raise_for_status()
            result = res.json()
            if not isinstance(result, list):
                raise ValueError
            return result
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(503, "Queue storage unavailable.") from exc

    def lookup(self, job_id):
        if self.url:
            return self.remote("GET", {"id": "eq." + job_id, "limit": 1})
        return self.read()

    def read(self):
        with self.lock:
            if self.url:
                rows = []
                while True:
                    page = self.remote("GET", {"order": "created.desc,id.desc", "offset": len(rows), "limit": 500})
                    if not page:
                        return rows
                    if rows and page[0]["id"] == rows[0]["id"]:
                        raise HTTPException(503, "Storage failed to paginate.")
                    rows.extend(page)
            if not self.file.exists():
                return []
            try:
                rows = json.loads(self.file.read_text(encoding="utf-8"))
                if not isinstance(rows, list):
                    raise ValueError
                return rows
            except (ValueError, OSError) as exc:
                raise HTTPException(503, "Local queue unreadable. Preserve jobs.json before recovery.") from exc

    def save(self, rows):
        self.directory.mkdir(parents=True, exist_ok=True)
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(rows), encoding="utf-8")
        temp.replace(self.file)

    def enqueue(self, entries):
        with self.lock:
            jobs = [dict(id=str(uuid4()), address=address, record=record, status="waiting",
                         stage="queued", created=now(), started=None, finished=None, detail="", note="", files=[])
                    for address, record in entries]
            if self.url:
                return self.remote("POST", {}, jobs)
            self.save(list(reversed(jobs)) + self.read())
            return jobs

    def claim(self):
        with self.lock:
            if self.url:
                if self.remote("GET", {"status": "eq.running", "limit": 1}):
                    raise HTTPException(409, "A job is already running.")
                waiting = self.remote("GET", {"status": "eq.waiting", "order": "created.asc,id.asc", "limit": 1})
            else:
                rows = self.read()
                if any(row["status"] == "running" for row in rows):
                    raise HTTPException(409, "A job is already running.")
                waiting = [row for row in reversed(rows) if row["status"] == "waiting"]
            if not waiting:
                return None
            return self.change(waiting[0]["id"], "waiting", {"status": "running", "started": now(), "stage": "research"})

    def change(self, job_id, expected, update):
        with self.lock:
            if self.url:
                changed = self.remote("PATCH", {"id": "eq." + job_id, "status": "eq." + expected}, update)
                if changed:
                    return changed[0]
            else:
                rows = self.read()
                for row in rows:
                    if row["id"] == job_id and row["status"] == expected:
                        row.update(update)
                        self.save(rows)
                        return row
            raise HTTPException(409, "Job missing or its status has changed.")
