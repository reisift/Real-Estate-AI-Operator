"""Dashboard-only preset reads. One DataSift connection per installation."""
import json
import os
import time
from threading import Lock
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

BASE = "https://apiv2.reisift.io/api/internal/"
DEMO_ID = UUID("624fcf5a-4de1-4168-b65b-e7b03951fe15")


class Preset(BaseModel):
    uuid: UUID
    title: str
    folderTitle: str


class Catalog(BaseModel):
    mode: str
    presets: list[Preset]
    offset: int
    more: bool


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    presetUuid: UUID
    offset: int = Field(default=0, ge=0, le=1000000)


class Property(BaseModel):
    uuid: UUID
    address: str


class Page(BaseModel):
    count: int
    results: list[Property]
    mode: str


_gate = Lock()
_next_read = 0.0
_retry_at = 0.0


def _limited(seconds):
    delay = int(seconds) + 1
    return HTTPException(429, f"DataSift is busy. Try again in {delay} seconds.", headers={"Retry-After": str(delay)})


def _read(key, route, body=None, params=None):
    global _next_read, _retry_at
    with _gate:
        if _retry_at > time.monotonic():
            raise _limited(_retry_at - time.monotonic())
        time.sleep(max(0, _next_read - time.monotonic()))
        _next_read = time.monotonic() + 0.8
        return _fetch(key, route, body, params)


def _fetch(key, route, body, params):
    global _retry_at
    headers = {"Authorization": "Api-Key " + key, "Accept": "application/json"}
    if route == "property/":
        headers["X-HTTP-Method-Override"] = "GET"
    try:
        response = httpx.request("POST" if body else "GET", BASE + route, headers=headers, params=params,
                                 json=body, timeout=12, follow_redirects=False)
        if response.status_code == 429:
            raw = response.headers.get("Retry-After", "")
            delay = max(1, int(raw)) if raw.isdecimal() else 60
            _retry_at = time.monotonic() + delay
            raise _limited(delay)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "DataSift read failed. Check the account and preset.") from exc


def _property(row):
    location = row.get("address") or row.get("full_address")
    if isinstance(location, dict):
        parts = [location.get(k) for k in ("street", "unit", "city", "state")]
        parts.append(location.get("zip5") or location.get("postal_code"))
        location = ", ".join(str(x) for x in parts if x)
    return Property(uuid=row.get("uuid") or row.get("id"), address=location or "Address unavailable")


def _conditions(raw):
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, dict):
        raise ValueError
    for _ in range(2):
        if isinstance(raw, dict) and "must" in raw:
            if set(raw) - {"must", "account"}:
                raise ValueError
            raw = raw["must"]
    if not isinstance(raw, dict) or not (set(raw) - {"account"}):
        raise ValueError
    return {k: v for k, v in raw.items() if k != "account"}


def install_filters(app: FastAPI, prefix: str, dashboard):
    mode = os.getenv(prefix + "_PRESET_MODE", "demo").strip().lower()
    key = os.getenv("DATASIFT_API_KEY", "").strip()

    def configured(request: Request):
        if request.headers.get("x-sift-preview") != "1":
            raise HTTPException(403, "Open filters from the signed-in dashboard.")
        if mode not in {"demo", "datasift"} or (mode == "datasift" and not key):
            raise HTTPException(503, "Check preset mode and the server's DataSift key.")

    guard = [Depends(dashboard), Depends(configured)]

    @app.get("/api/sift/presets", dependencies=guard)
    def presets(offset: int = Query(0, ge=0, le=1000000)) -> Catalog:
        if mode == "demo":
            demo = [Preset(uuid=DEMO_ID, title="Knoxville sample", folderTitle="Demo")]
            demo.extend(Preset(uuid=UUID(int=i), title=f"Example preset {i}", folderTitle="Demo")
                        for i in range(2, 29))
            return Catalog(mode=mode, presets=demo[offset:offset+25], offset=offset, more=len(demo) > offset+25)
        try:
            data = _read(key, "filter-preset/", params={
                "type": "properties", "offset": offset, "limit": 25, "ordering": "title",
            })
            if isinstance(data, list):
                rows, more = data[offset:offset+25], len(data) > offset+25
            else:
                rows = data["results"]
                more = bool(data.get("next")) or int(data.get("count", 0)) > offset + len(rows)
            if len(rows) > 25 or (not rows and more):
                raise ValueError
            items = []
            for row in rows:
                folder = row.get("folder")
                name = folder.get("title") if isinstance(folder, dict) else row.get("folder_title")
                items.append(Preset(uuid=row["uuid"], title=row["title"],
                                    folderTitle=name or (f"Folder {folder}" if isinstance(folder, str) else "Records")))
            return Catalog(mode=mode, presets=items, offset=offset, more=more)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(502, "DataSift returned an incomplete preset catalog.") from exc

    @app.post("/api/sift/properties/search", dependencies=guard)
    def search(body: Search) -> Page:
        """Preview a saved Records filter. Never accept raw or empty search conditions."""
        if mode == "demo":
            if body.presetUuid != DEMO_ID and not 2 <= body.presetUuid.int <= 28:
                raise HTTPException(404, "Unknown demo preset.")
            total = 3 if body.presetUuid == DEMO_ID else 31
            rows = [Property(uuid=UUID(int=i), address=f"{i} Example Lane, Knoxville, TN") for i in range(1, total+1)]
            return Page(count=len(rows), results=rows[body.offset:body.offset+25], mode=mode)
        try:
            saved = _read(key, f"filter-preset/{body.presetUuid}/")
            if str(saved["uuid"]) != str(body.presetUuid) or saved.get("type", "properties") != "properties":
                raise ValueError
            must = _conditions(saved.get("filters") or saved.get("filter_data") or saved.get("query"))
            query = _read(key, "filter-preset/compile/", {"filters": {"must": must}})
            ready = _conditions(query["query"])
            response = _read(key, "property/", {"limit": 25, "offset": body.offset, "query": {"must": ready}})
            rows = response["results"]
            if not isinstance(rows, list) or len(rows) > 25 or (not rows and int(response["count"]) > body.offset):
                raise ValueError
            return Page(mode=mode, count=int(response["count"]), results=[_property(row) for row in rows])
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise HTTPException(502, "Cannot verify this Records filter. Check it in DataSift.") from exc
