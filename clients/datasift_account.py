"""DataSift account helpers. API key only.

Lists and creates the things an operations agent is asked for: custom fields,
records filter presets, SiftMap filters, tasks, and the SiftLine board.
Reads run immediately. A create returns the body it would send until commit=True.

Routes are the published spec (https://developers.datasift.ai/_bundle/apis/datasift.json)
plus the SiftLine column list the concierge build already uses. Auth is
Authorization: Api-Key. No email, no password, no JWT.

  python clients/datasift_account.py custom-fields
  python clients/datasift_account.py siftline
  python clients/datasift_account.py create-filter-folder --title "Hot Lists" --commit
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from datasift_auth import BASE_URLS, DataSiftAuthError, get_headers
from datasift_crm import CRMClient, CRMError
from throttle import DEFAULT_THROTTLE

PORTAL_URL = "https://developers.datasift.ai/"


def _rows(payload: Any) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("results") or payload.get("data") or []
    return []


def custom_field_body(
    *,
    label: str,
    field_type: str,
    group_id: int | str | None = None,
    options: list[str] | None = None,
) -> dict:
    body: dict = {
        "entity_type": "property",
        "label": label,
        "field_type": field_type,
        "required": False,
        "is_active": True,
    }
    if group_id is not None:
        body["group_id"] = group_id
    if options:
        body["options"] = [{"label": option} for option in options]
    return body


def filter_preset_body(*, folder: str, title: str, must: dict, quick_filter: bool = False) -> dict:
    return {
        "title": title,
        "folder": folder,
        "quick_filter": quick_filter,
        "filters": {"must": must},
        "type": "properties",
    }


def map_filter_body(*, name: str, filter_data: dict, description: str = "", auto_add: bool = False) -> dict:
    return {
        "name": name,
        "description": description,
        "auto_add_enabled": auto_add,
        "replace_owners_enabled": False,
        "lists": [],
        "tags": [],
        "filter_data": filter_data,
    }


class Account:
    def __init__(self) -> None:
        self.crm = CRMClient()

    def _get(self, path: str, params: dict | None = None) -> Any:
        return self.crm._request(path, params=params)

    def _send(self, path: str, body: dict | None, *, method: str = "POST") -> Any:
        return self.crm._request(path, method=method, body=body)

    def _map(self, path: str, *, method: str = "GET", body: dict | None = None, params: dict | None = None) -> Any:
        DEFAULT_THROTTLE.wait()
        url = BASE_URLS["map"] + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        headers = get_headers(content_type="application/json" if body is not None else None)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:400]
            if e.code == 401:
                raise DataSiftAuthError(f"DataSift rejected the API key on {method} {path}. {text}") from e
            raise CRMError(f"HTTP {e.code} on {method} {path}: {text}") from e

    def custom_fields(self) -> list[dict]:
        rows = _rows(self._get("/api/internal/custom-fields/", {"limit": 500, "offset": 0}))
        out = []
        for row in rows:
            group = row.get("group") or {}
            out.append(
                {
                    "id": row.get("id"),
                    "label": row.get("label"),
                    "field_type": row.get("field_type"),
                    "group": group.get("label") if isinstance(group, dict) else None,
                    "options": [opt.get("label") for opt in (row.get("options") or []) if opt.get("label")],
                }
            )
        return out

    def custom_field_groups(self) -> list[dict]:
        rows = _rows(self._get("/api/internal/custom-fields/group/", {"limit": 200, "offset": 0}))
        return [{"id": row.get("id"), "label": row.get("label")} for row in rows]

    def create_custom_field_group(self, label: str, *, commit: bool) -> dict:
        body = {"entity_type": "property", "label": label, "is_active": True}
        if not commit:
            return {"commit": False, "method": "POST", "path": "/api/internal/custom-fields/group/", "body": body}
        return self._send("/api/internal/custom-fields/group/", body)

    def create_custom_field(self, body: dict, *, commit: bool) -> dict:
        path = "/api/internal/custom-fields/"
        if not commit:
            return {"commit": False, "method": "POST", "path": path, "body": body}
        return self._send(path, body)

    def filter_folders(self) -> list[dict]:
        rows = _rows(self._get("/api/internal/filter-preset-folder/", {"limit": 200, "offset": 0, "type": "properties"}))
        return [{"uuid": row.get("uuid"), "title": row.get("title"), "type": row.get("type")} for row in rows]

    def filter_presets(self) -> list[dict]:
        rows = _rows(self._get("/api/internal/filter-preset/", {"limit": 200, "offset": 0, "type": "properties"}))
        return [
            {"uuid": row.get("uuid"), "title": row.get("title"), "folder": row.get("folder")}
            for row in rows
        ]

    def create_filter_folder(self, title: str, *, commit: bool) -> dict:
        body = {"title": title, "type": "properties"}
        path = "/api/internal/filter-preset-folder/"
        if not commit:
            return {"commit": False, "method": "POST", "path": path, "body": body}
        return self._send(path, body)

    def create_filter_preset(self, body: dict, *, commit: bool) -> dict:
        path = "/api/internal/filter-preset/"
        if not commit:
            return {"commit": False, "method": "POST", "path": path, "body": body}
        return self._send(path, body)

    def siftline(self) -> list[dict]:
        boards = _rows(self._get("/api/internal/siftline/board/", {"limit": 100, "offset": 0}))
        out = []
        for board in boards:
            uuid = board.get("uuid")
            columns = board.get("columns") or []
            if uuid and not columns:
                try:
                    columns = _rows(self._get(f"/api/internal/siftline/board/{uuid}/column/", {"limit": 100, "offset": 0}))
                except CRMError:
                    columns = []
            out.append(
                {
                    "uuid": uuid,
                    "title": board.get("title"),
                    "columns": [{"uuid": col.get("uuid"), "title": col.get("title")} for col in columns],
                }
            )
        return out

    def tasks(self) -> list[dict]:
        rows = _rows(self._get("/api/internal/task/", {"limit": 100, "offset": 0}))
        return [
            {
                "uuid": row.get("uuid"),
                "title": row.get("title"),
                "completed": bool(row.get("completed") or row.get("completed_at")),
            }
            for row in rows
        ]

    def task_on_records(self, task_uuid: str) -> list[dict]:
        rows = _rows(self._get(f"/api/internal/task/{task_uuid}/property/", {"limit": 100, "offset": 0}))
        return [{"uuid": row.get("uuid") or row.get("property"), "address": row.get("address")} for row in rows]

    def task_presets(self) -> list[dict]:
        groups = _rows(self._get("/api/internal/task-group/", {"limit": 100, "offset": 0}))
        out = []
        for group in groups:
            gid = group.get("uuid")
            presets = []
            if gid:
                presets = _rows(
                    self._get(f"/api/internal/task-group/{gid}/task-preset/", {"limit": 100, "offset": 0})
                )
            for preset in presets:
                out.append(
                    {
                        "uuid": preset.get("uuid"),
                        "title": preset.get("title"),
                        "group": group.get("title"),
                    }
                )
        return out

    def create_task(self, *, property_uuid: str, preset_uuid: str, commit: bool) -> dict:
        body = {
            "timezone": "America/New_York",
            "task_preset": preset_uuid,
            "assigned_to_property": property_uuid,
        }
        path = "/api/internal/task/create-by-preset/"
        if not commit:
            return {"commit": False, "method": "POST", "path": path, "body": body}
        return self._send(path, body)

    def map_filters(self) -> list[dict]:
        payload = self._map("/filters/", params={"scope": "account", "page_size": 100, "is_active": "true"})
        return [
            {"id": row.get("id"), "name": row.get("name"), "favorite": bool(row.get("is_favorite"))}
            for row in _rows(payload)
        ]

    def create_map_filter(self, body: dict, *, commit: bool) -> dict:
        if not commit:
            return {"commit": False, "method": "POST", "path": "https://map.reisift.io/filters/", "body": body}
        return self._map("/filters/", method="POST", body=body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DataSift account helpers. API key only.")
    parser.add_argument(
        "action",
        choices=[
            "custom-fields",
            "custom-field-groups",
            "filter-folders",
            "filter-presets",
            "siftline",
            "tasks",
            "task-presets",
            "map-filters",
            "create-custom-field-group",
            "create-custom-field",
            "create-filter-folder",
            "create-filter-preset",
            "create-map-filter",
            "create-task",
        ],
    )
    parser.add_argument("--commit", action="store_true", help="Send the create. Without this, print the body only.")
    parser.add_argument("--title")
    parser.add_argument("--label")
    parser.add_argument("--field-type")
    parser.add_argument("--group-id")
    parser.add_argument("--options", help="Comma-separated select options")
    parser.add_argument("--folder")
    parser.add_argument("--must", help="JSON object, the records filter must clause")
    parser.add_argument("--name")
    parser.add_argument("--filter-data", help="JSON object, the SiftMap filter_data")
    parser.add_argument("--auto-add", action="store_true", help="SiftMap filter keeps pulling new matches. Spends usage.")
    parser.add_argument("--property")
    parser.add_argument("--preset")
    parser.add_argument("--task")
    args = parser.parse_args(argv)

    try:
        account = Account()
        if args.action == "custom-fields":
            result = account.custom_fields()
        elif args.action == "custom-field-groups":
            result = account.custom_field_groups()
        elif args.action == "filter-folders":
            result = account.filter_folders()
        elif args.action == "filter-presets":
            result = account.filter_presets()
        elif args.action == "siftline":
            result = account.siftline()
        elif args.action == "tasks":
            result = account.tasks()
        elif args.action == "task-presets":
            result = account.task_presets()
        elif args.action == "map-filters":
            result = account.map_filters()
        elif args.action == "create-custom-field-group":
            result = account.create_custom_field_group(args.title or args.label or "", commit=args.commit)
        elif args.action == "create-custom-field":
            options = [part.strip() for part in (args.options or "").split(",") if part.strip()]
            body = custom_field_body(
                label=args.label or "",
                field_type=args.field_type or "text",
                group_id=args.group_id,
                options=options,
            )
            result = account.create_custom_field(body, commit=args.commit)
        elif args.action == "create-filter-folder":
            result = account.create_filter_folder(args.title or "", commit=args.commit)
        elif args.action == "create-filter-preset":
            must = json.loads(args.must or "{}")
            result = account.create_filter_preset(
                filter_preset_body(folder=args.folder or "", title=args.title or "", must=must),
                commit=args.commit,
            )
        elif args.action == "create-map-filter":
            result = account.create_map_filter(
                map_filter_body(
                    name=args.name or "",
                    filter_data=json.loads(args.filter_data or "{}"),
                    auto_add=args.auto_add,
                ),
                commit=args.commit,
            )
        elif args.action == "create-task":
            result = account.create_task(
                property_uuid=args.property or "",
                preset_uuid=args.preset or "",
                commit=args.commit,
            )
        else:
            result = account.task_on_records(args.task or "")
    except (DataSiftAuthError, CRMError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "portal": PORTAL_URL}))
        return 2 if isinstance(exc, DataSiftAuthError) else 1
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
