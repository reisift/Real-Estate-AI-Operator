"""Preview and read simulated SiftEmail jobs only. Caller configures the base URL and Bearer API key."""
from uuid import UUID

import json
import os
from urllib.parse import urlsplit

import httpx


def preview(client: httpx.Client, job_id: str, plan: dict) -> dict:
    response = client.put(f"/api/jobs/{UUID(job_id)}", json=plan)
    response.raise_for_status()
    return response.json()


def status(client: httpx.Client, job_id: str) -> dict:
    response = client.get(f"/api/jobs/{UUID(job_id)}")
    response.raise_for_status()
    return response.json()


def connect() -> httpx.Client:
    url = os.environ["SIFTEMAIL_URL"].rstrip("/")
    key = os.environ["SIFTEMAIL_API_KEY"].strip()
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
