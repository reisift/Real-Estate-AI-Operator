"""Process one explicit assignment. Never publish a note or open a paid source."""
import argparse
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

from src.stages import open_stages


def run_one(client):
    response = client.post("/api/jobs/claim")
    response.raise_for_status()
    job = response.json()["job"]
    if not job:
        return None
    stages = open_stages()
    # Fail closed until the provider adapters return verified findings.
    pending = [s["name"] for s in stages if s["status"] != "done"]
    reason = "Providers pending: " + ", ".join(pending) if pending else "No verified findings."
    response = client.post(f"/api/jobs/{job['id']}/finish", json={
        "status": "failed", "stage": "blocked", "detail": reason,
    })
    response.raise_for_status()
    return response.json()["job"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-queue", required=True, action="store_true",
                        help="Claim one test job and report missing providers.")
    parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    url = os.environ["SIFTDEEP_URL"]
    key = os.environ["SIFTDEEP_WORKER_KEY"].strip()
    host = urlsplit(url)
    if not key or not host.hostname or (host.scheme != "https" and host.hostname not in ("localhost", "127.0.0.1")):
        parser.error("Configure the worker key and a secure queue URL.")
    with httpx.Client(base_url=url, headers={"Authorization": f"Bearer {key}"}, timeout=30) as client:
        job = run_one(client)
        print(job["detail"] if job else "No jobs waiting.")


if __name__ == "__main__":
    main()
