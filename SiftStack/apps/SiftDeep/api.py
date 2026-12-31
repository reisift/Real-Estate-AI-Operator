"""One SiftDeep installation owns one customer queue. Start with uvicorn api:app."""
from __future__ import annotations

from pathlib import Path
import json
import os
import secrets
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials, HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from record_filters import install_filters
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from dotenv import load_dotenv
from queue_store import Queue, now

ROOT = Path(__file__).resolve().parent
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Addresses(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: Text | None = None
    addresses: list[Text] = Field(default_factory=list, max_length=500)

    def entries(self):
        if bool(self.address) == bool(self.addresses):
            raise HTTPException(422, "Send one address or a list of addresses.")
        return [(addr, "") for addr in ([self.address] if self.address else self.addresses)]


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    record: UUID
    address: Text


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: list[Target] = Field(min_length=1, max_length=500)


class Finish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["failed", "done"]
    stage: Text
    detail: Text
    note: str = Field(default="", max_length=30000)
    files: list[dict[str, str]] = Field(default_factory=list, max_length=25)


class Result(BaseModel):
    id: UUID
    address: str
    record: str
    status: Literal["waiting", "running", "failed", "done"]
    stage: str
    detail: str
    note: str
    files: list[dict]
    created: str
    started: str | None
    finished: str | None


class Jobs(BaseModel):
    jobs: list[Result]
    store: str


class Job(BaseModel):
    job: Result | None


def create_app():
    queue = Queue(Path(os.getenv("DATA_DIR") or ROOT / "server-data"))
    keys = queue.directory / "agent-key.json"
    api = FastAPI(title="SiftDeep", version="1.0", description="Single-account research queue. Results return to Operator.")
    admin = HTTPBasic(realm="SiftDeep")
    bearer = HTTPBearer(auto_error=False)

    def read_key():
        if not keys.exists():
            return ""
        try:
            key = json.loads(keys.read_text(encoding="utf-8"))["key"]
            if not isinstance(key, str) or not key:
                raise ValueError
            return key
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise HTTPException(503, "Agent key storage unreadable.") from exc

    def dashboard(login: HTTPBasicCredentials = Depends(admin)):
        password = os.getenv("SIFTDEEP_DASHBOARD_PASSWORD")
        if not password:
            raise HTTPException(503, "Set SIFTDEEP_DASHBOARD_PASSWORD first.")
        if login.username != "operator" or not secrets.compare_digest(login.password.encode(), password.encode()):
            raise HTTPException(401, "Sign in to SiftDeep.", headers={"WWW-Authenticate": 'Basic realm="SiftDeep"'})

    def agent(request: Request, token: HTTPAuthorizationCredentials | None = Depends(bearer)):
        key = read_key()
        scheme, _, raw = request.headers.get("authorization", "").partition(" ")
        supplied = token.credentials if token else raw if scheme.lower() == "api-key" else ""
        if not key or not secrets.compare_digest(key.encode(), supplied.encode()):
            raise HTTPException(401, "Worker or agent key required.")

    def worker(token: HTTPAuthorizationCredentials | None = Depends(bearer)):
        secret = os.getenv("SIFTDEEP_WORKER_KEY", "")
        if not secret or secret == read_key() or not token or not secrets.compare_digest(token.credentials.encode(), secret.encode()):
            raise HTTPException(401, "Worker key required.")

    @api.middleware("http")
    async def protect_writes(request: Request, call_next):
        if request.method == "POST" and request.url.path in {"/api/jobs", "/api/agent-key"}:
            if request.headers.get("x-siftdeep-dashboard") != "1":
                return JSONResponse({"detail": "Use the dashboard."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @api.get("/api/health")
    def health():
        if not os.getenv("SIFTDEEP_DASHBOARD_PASSWORD"):
            raise HTTPException(503, "Dashboard not configured.")
        if queue.url:
            queue.remote("GET", {"select": "id", "limit": 1})
        else:
            queue.read()
        return {"ok": True, "store": queue.store}

    @api.get("/api/jobs", dependencies=[Depends(dashboard)])
    def dashboard_jobs() -> Jobs:
        return Jobs(jobs=queue.read(), store=queue.store)

    @api.post("/api/jobs", dependencies=[Depends(dashboard)])
    def add_from_dashboard(body: Addresses) -> Jobs:
        return Jobs(jobs=queue.enqueue(body.entries()), store=queue.store)

    @api.get("/api/agent-key", dependencies=[Depends(dashboard)])
    def key_status():
        key = read_key()
        return {"set": bool(key), "hint": key[-4:]}

    @api.post("/api/agent-key", dependencies=[Depends(dashboard)])
    def rotate_key():
        with queue.lock:
            queue.directory.mkdir(parents=True, exist_ok=True)
            key = secrets.token_hex(32)
            row = {"key": key, "hint": key[-4:], "created": now()}
            temp = keys.with_suffix(".tmp")
            temp.write_text(json.dumps(row), encoding="utf-8")
            temp.chmod(0o600)
            temp.replace(keys)
            return row

    @api.post("/api/agent/jobs", dependencies=[Depends(agent)])
    def submit(body: Assignment | Addresses) -> Jobs:
        """Prefer confirmed record IDs. Address-only jobs remain unlinked until verified."""
        entries = [(t.address, str(t.record)) for t in body.targets] if isinstance(body, Assignment) else body.entries()
        return Jobs(jobs=queue.enqueue(entries), store=queue.store)

    @api.get("/api/agent/jobs/{job_id}", dependencies=[Depends(agent)])
    def result(job_id: UUID) -> Job:
        for row in queue.lookup(str(job_id)):
            if row["id"] == str(job_id):
                return Job(job=row)
        raise HTTPException(404, "Job not found.")

    @api.post("/api/jobs/claim", dependencies=[Depends(worker)])
    def claim() -> Job:
        return Job(job=queue.claim())

    @api.post("/api/jobs/{job_id}/finish", dependencies=[Depends(worker)])
    def finish(job_id: UUID, body: Finish) -> Job:
        if body.status == "done" and not body.note.strip():
            raise HTTPException(422, "A completed job needs findings.")
        return Job(job=queue.change(str(job_id), "running", {**body.model_dump(), "finished": now()}))

    @api.get("/", include_in_schema=False, dependencies=[Depends(dashboard)])
    @api.get("/settings", include_in_schema=False, dependencies=[Depends(dashboard)])
    def page():
        index = ROOT / "dist/index.html"
        if not index.is_file():
            raise HTTPException(503, "Build the dashboard with npm run build.")
        return FileResponse(index)

    install_filters(api, "SIFTDEEP", dashboard)
    api.mount("/assets", StaticFiles(directory=ROOT / "dist/assets", check_dir=False), name="assets")
    return api


load_dotenv(ROOT / ".env")
app = create_app()
