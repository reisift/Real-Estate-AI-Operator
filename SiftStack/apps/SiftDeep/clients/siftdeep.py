"""Operator-side queue adapter. Store only the agent key on this side."""
import json
import os
from urllib.parse import urlsplit

import httpx


def submit(client: httpx.Client, targets: list[dict]) -> list[dict]:
    response = client.post("/api/agent/jobs", json={"targets": targets})
    response.raise_for_status()
    return response.json()["jobs"]


def result(client: httpx.Client, job_id: str) -> dict:
    from uuid import UUID

    response = client.get(f"/api/agent/jobs/{UUID(job_id)}")
    response.raise_for_status()
    return response.json()["job"]


def connect() -> httpx.Client:
    url = os.environ["SIFTDEEP_URL"].rstrip("/")
    key = os.environ["SIFTDEEP_API_KEY"].strip()
    parsed = urlsplit(url)
    if not key or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Set a valid app URL and API key.")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost")):
        raise ValueError("Use HTTPS outside localhost.")
    return httpx.Client(base_url=url, headers={"Authorization": "Bearer " + key}, timeout=30)


if __name__ == "__main__":
    try:
        with connect() as client:
            response = client.get("/api/health")
            ok = response.is_success and response.json().get("ok") is True
    except (KeyError, ValueError, httpx.HTTPError, AttributeError):
        ok = False
    print(json.dumps({"ok": ok}))
    raise SystemExit(0 if ok else 1)
