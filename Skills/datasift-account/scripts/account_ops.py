"""Quinn's account tool. Reads run. Creates wait for commit."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _repo() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "clients" / "datasift_account.py").is_file():
            return parent
    raise RuntimeError("clients/datasift_account.py is not in a parent folder")


def _flag(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def run(action: str, *, commit: bool = False, **kwargs) -> dict:
    repo = _repo()
    sys.path.insert(0, str(repo / "clients"))
    import datasift_account as account

    try:
        client = account.Account()
    except account.DataSiftAuthError as exc:
        return {"ok": False, "exit_code": 2, "error": str(exc)}

    try:
        if action == "custom-fields":
            result = client.custom_fields()
        elif action == "custom-field-groups":
            result = client.custom_field_groups()
        elif action == "filter-folders":
            result = client.filter_folders()
        elif action == "filter-presets":
            result = client.filter_presets()
        elif action == "siftline":
            result = client.siftline()
        elif action == "tasks":
            result = client.tasks()
        elif action == "task-presets":
            result = client.task_presets()
        elif action == "map-filters":
            result = client.map_filters()
        elif action == "task-records":
            result = client.task_on_records(str(kwargs.get("task") or ""))
        elif action == "create-custom-field-group":
            result = client.create_custom_field_group(str(kwargs.get("title") or ""), commit=commit)
        elif action == "create-custom-field":
            options = kwargs.get("options") or []
            if isinstance(options, str):
                options = [part.strip() for part in options.split(",") if part.strip()]
            body = account.custom_field_body(
                label=str(kwargs.get("label") or ""),
                field_type=str(kwargs.get("field_type") or "text"),
                group_id=kwargs.get("group_id"),
                options=options,
            )
            result = client.create_custom_field(body, commit=commit)
        elif action == "create-filter-folder":
            result = client.create_filter_folder(str(kwargs.get("title") or ""), commit=commit)
        elif action == "create-filter-preset":
            must = kwargs.get("must") or {}
            if isinstance(must, str):
                must = json.loads(must)
            result = client.create_filter_preset(
                account.filter_preset_body(
                    folder=str(kwargs.get("folder") or ""),
                    title=str(kwargs.get("title") or ""),
                    must=must,
                ),
                commit=commit,
            )
        elif action == "create-map-filter":
            data = kwargs.get("filter_data") or {}
            if isinstance(data, str):
                data = json.loads(data)
            result = client.create_map_filter(
                account.map_filter_body(
                    name=str(kwargs.get("name") or ""),
                    filter_data=data,
                    auto_add=_flag(kwargs.get("auto_add")),
                ),
                commit=commit,
            )
        elif action == "create-task":
            result = client.create_task(
                property_uuid=str(kwargs.get("property") or ""),
                preset_uuid=str(kwargs.get("preset") or ""),
                commit=commit,
            )
        else:
            return {"ok": False, "exit_code": 1, "error": f"Unknown action {action}"}
    except (account.CRMError, account.DataSiftAuthError, json.JSONDecodeError) as exc:
        code = 2 if isinstance(exc, account.DataSiftAuthError) else 1
        return {"ok": False, "exit_code": code, "error": str(exc), "portal": account.PORTAL_URL}
    return {"ok": True, "exit_code": 0, "result": result}
