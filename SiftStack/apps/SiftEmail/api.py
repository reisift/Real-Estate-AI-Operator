"""Single-process synthetic rehearsal only. No clients, providers, or CRM connections."""
import os
import secrets
from collections import Counter
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, HTTPBasic, HTTPBasicCredentials
from record_filters import install_filters
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

APP = "SiftEmail"
PREFIX = APP.upper()
DIST = Path(__file__).resolve().parent / "dist"
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
State = Literal["preview", "cancelled", "suppressed", "submitted", "delivered", "replied", "failed"]
bearer = HTTPBearer(auto_error=False)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Recipient(Strict):
    owner: Name
    record: Name
    contact: str = Field(pattern=r"^demo-[a-z0-9-]{1,64}$")
    message: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    subject: Name


class Preview(Strict):
    account: Name
    preset: Name
    touch: Name
    sender: Name
    recipients: list[Recipient] = Field(min_length=1, max_length=500)


class Event(Strict):
    event_id: UUID
    contact: str = Field(pattern=r"^demo-[a-z0-9-]{1,64}$")
    kind: Literal["suppress", "delivered", "replied", "failed"]


class Receipt(BaseModel):
    job_id: UUID
    revision: UUID = Field(default_factory=uuid4)
    simulation: bool = True
    phase: Literal["preview", "cancelled", "submitted"]
    plan: Preview
    statuses: dict[str, State]


class Summary(BaseModel):
    job_id: UUID
    preset: str
    phase: str
    sender: str
    touch: str
    counts: dict[str, int]


class Overview(BaseModel):
    account: str
    configured: bool
    jobs: list[Summary]


def create_app():
    app = FastAPI(title=APP + " | Simulation only", version="0.1",
                  description="Synthetic contacts only. No messages leave this process. State resets on restart.")
    account = os.getenv(PREFIX + "_ACCOUNT", "")
    keys = {role: os.getenv(PREFIX + "_" + role, "") for role in ["API_KEY", "REVIEW_KEY"]}
    jobs: dict[UUID, Receipt] = {}
    events: dict[UUID, tuple[UUID, Event]] = {}
    suppressed = set()
    used = set()
    lock = Lock()

    def require(role):
        def check(token: HTTPAuthorizationCredentials | None = Depends(bearer)):
            if not account or not all(keys.values()) or len(set(keys.values())) != 2:
                raise HTTPException(503, "Configure one account and two distinct rehearsal keys.")
            if not token or not secrets.compare_digest(token.credentials.encode(), keys[role].encode()):
                raise HTTPException(401, "Wrong credential for this action.")
        return [Depends(check)]

    def existing(job_id):
        if job_id not in jobs:
            raise HTTPException(404, "Unknown job.")
        return jobs[job_id]

    @app.get("/api/health")
    def health():
        return {"ok": bool(account and all(keys.values()) and len(set(keys.values())) == 2), "simulation": True}

    @app.put("/api/jobs/{job_id}", dependencies=require("API_KEY"))
    def preview(job_id: UUID, body: Preview) -> Receipt:
        """The caller assigns a stable UUID. A changed plan needs a new ID."""
        if body.account != account:
            raise HTTPException(403, "Account mismatch.")
        for field in ["owner", "record", "contact"]:
            if len({getattr(row, field) for row in body.recipients}) != len(body.recipients):
                raise HTTPException(422, "Duplicate " + field)
        with lock:
            if job_id in jobs:
                if jobs[job_id].plan != body:
                    raise HTTPException(409, "That UUID already identifies another preview.")
            else:
                jobs[job_id] = Receipt(job_id=job_id, phase="preview", plan=body,
                    statuses={r.contact: "suppressed" if r.contact in suppressed else "preview" for r in body.recipients})
            return jobs[job_id].model_copy(deep=True)

    @app.get("/api/jobs/{job_id}", dependencies=require("API_KEY"))
    def status(job_id: UUID) -> Receipt:
        with lock:
            return existing(job_id).model_copy(deep=True)

    @app.post("/api/jobs/{job_id}/cancel", dependencies=require("API_KEY"))
    def cancel(job_id: UUID) -> Receipt:
        with lock:
            job = existing(job_id)
            if job.phase == "submitted":
                raise HTTPException(409, "Already submitted.")
            job.phase = "cancelled"
            job.statuses = dict.fromkeys(job.statuses, "cancelled")
            return job.model_copy(deep=True)

    @app.post("/api/jobs/{job_id}/submit", dependencies=require("REVIEW_KEY"))
    def submit(job_id: UUID, revision: UUID) -> Receipt:
        """Simulate review of this exact immutable preview. Never authorizes a live send."""
        with lock:
            job = existing(job_id)
            if job.revision != revision:
                raise HTTPException(409, "Review the current preview.")
            if job.phase == "cancelled":
                raise HTTPException(409, "Cancelled.")
            if job.phase == "preview":
                for row in job.plan.recipients:
                    touch = {(job.plan.touch, field, getattr(row, field)) for field in ("owner", "record", "contact")}
                    if row.contact in suppressed or touch & used:
                        job.statuses[row.contact] = "suppressed"
                    else:
                        used.update(touch)
                        job.statuses[row.contact] = "submitted"
                job.phase = "submitted"
            return job.model_copy(deep=True)

    @app.post("/api/jobs/{job_id}/events", dependencies=require("REVIEW_KEY"))
    def simulate_event(job_id: UUID, body: Event) -> Receipt:
        """Feed synthetic events. A production adapter must authenticate real callbacks."""
        with lock:
            job = existing(job_id)
            if body.event_id in events:
                if events[body.event_id] != (job_id, body):
                    raise HTTPException(409, "Event ID reused.")
                return job.model_copy(deep=True)
            current = job.statuses.get(body.contact)
            if current is None:
                raise HTTPException(422, "Contact outside preview.")
            if body.kind == "suppress":
                suppressed.add(body.contact)
                for pending in jobs.values():
                    if pending.statuses.get(body.contact) == "preview":
                        pending.statuses[body.contact] = "suppressed"
            elif current == "submitted" or (current == "delivered" and body.kind == "replied"):
                job.statuses[body.contact] = body.kind
            else:
                raise HTTPException(409, "Event out of sequence.")
            events[body.event_id] = (job_id, body)
            return job.model_copy(deep=True)

    login = HTTPBasic(realm=APP)

    def dashboard(auth: HTTPBasicCredentials = Depends(login)):
        password = os.getenv(PREFIX + "_DASHBOARD_PASSWORD", "")
        if not password or password in keys.values():
            raise HTTPException(503, "Configure a distinct dashboard password.")
        if auth.username != "operator" or not secrets.compare_digest(auth.password.encode(), password.encode()):
            raise HTTPException(401, "Sign in.", headers={"WWW-Authenticate": f'Basic realm="{APP}"'})

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/", dependencies=[Depends(dashboard)], include_in_schema=False)
    @app.get("/settings", dependencies=[Depends(dashboard)], include_in_schema=False)
    def page():
        path = DIST / "index.html"
        if not path.is_file():
            raise HTTPException(503, "Build the dashboard with npm run build.")
        return FileResponse(path)

    @app.get("/api/dashboard", dependencies=[Depends(dashboard)])
    def overview() -> Overview:
        with lock:
            return Overview(account=account, configured=health()["ok"], jobs=[
                Summary(job_id=job.job_id, preset=job.plan.preset, phase=job.phase,
                        sender=job.plan.sender, touch=job.plan.touch, counts=dict(Counter(job.statuses.values())))
                for job in reversed(jobs.values())
            ])

    @app.get("/api/dashboard/jobs/{job_id}", dependencies=[Depends(dashboard)])
    def inspect_job(job_id: UUID) -> Receipt:
        return status(job_id)

    @app.post("/api/dashboard/example", dependencies=[Depends(dashboard)])
    def example(request: Request) -> Receipt:
        """Create one idempotent synthetic preview on the demo account only."""
        if request.headers.get("x-sift-preview") != "1" or account != "demo" or not health()["ok"]:
            raise HTTPException(403, "Example batches require the configured demo account.")
        recipients = [
            Recipient(owner=name, record=f"example-{i}", contact=f"demo-{i}",
                      message=f"Hi {name}, this is a sample message for our Knoxville campaign.",
                      subject="Sample property inquiry")
            for i, name in enumerate(["Alex", "Casey", "Jordan"], 1)
        ]
        return preview(UUID("1abd1313-1f04-4b24-a9aa-00dd6e8a4780"),
                       Preview(account="demo", preset="Knoxville · First contact", sender="Demo team",
                               touch="First contact", recipients=recipients))

    install_filters(app, "SIFTEMAIL", dashboard)
    app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")

    return app


app = create_app()
