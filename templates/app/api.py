"""Start here. Add typed, authenticated operations behind this health check."""
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Example app", version="0.1")


class Health(BaseModel):
    ok: bool


@app.get("/api/health")
def health() -> Health:
    """Process readiness only. Add dependency checks when the app needs them."""
    return Health(ok=True)
