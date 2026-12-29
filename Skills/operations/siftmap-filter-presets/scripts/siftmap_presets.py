"""Saved SiftMap filters. Preview until commit. auto_add needs a confirm code.

    python Skills/operations/siftmap-filter-presets/scripts/siftmap_presets.py list
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _library():
    for parent in Path(__file__).resolve().parents:
        if (parent / "clients" / "datasift_account.py").is_file():
            clients = str(parent / "clients")
            if clients not in sys.path:
                sys.path.insert(0, clients)
            import datasift_account

            return datasift_account
    raise RuntimeError("clients/datasift_account.py is not in a parent folder")


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def _obj(value: Any, name: str) -> dict:
    if value in (None, ""):
        return {}
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object.")
    return value


def _filter_data(args: dict) -> dict:
    data = _obj(args.get("filter_data"), "filter_data")
    if data:
        if "filters" not in data and "addresses" not in data:
            return {"filters": data}
        return data
    filters = _obj(args.get("filters"), "filters")
    addresses = args.get("addresses")
    if isinstance(addresses, str):
        addresses = json.loads(addresses)
    out: dict = {}
    if filters:
        out["filters"] = filters
    if addresses:
        out["addresses"] = addresses
    if not out:
        raise ValueError("Pass filter_data, or filters and addresses.")
    return out


def run(args: dict | None = None) -> dict:
    _load_env()
    lib = _library()
    args = dict(args or {})
    action = str(args.pop("action", "") or "").strip()
    commit = _flag(args.pop("commit", False))
    confirm = str(args.pop("confirm", "") or "")
    if not action:
        return {"ok": False, "exit_code": 1, "error": "Name the action.", "actions": _actions()}
    try:
        account = lib.Account()
        result = _dispatch(account, action, args, commit=commit, confirm=confirm)
    except lib.DataSiftAuthError as exc:
        return {"ok": False, "exit_code": 2, "error": str(exc)}
    except (lib.CRMError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return {"ok": False, "exit_code": 1, "error": str(exc), "portal": lib.PORTAL_URL}
    return {"ok": True, "exit_code": 0, "action": action, "result": result}


def _actions() -> list[str]:
    return ["list", "show", "keys", "search", "create", "update", "delete"]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "list":
        return account.map_filters()
    if action == "show":
        filter_id = args.get("filter_id") or args.get("id") or args.get("name")
        if not filter_id:
            raise ValueError("Pass filter_id.")
        if not str(filter_id).isdigit():
            hits = [r for r in account.map_filters() if str(r.get("name") or "").lower() == str(filter_id).lower()]
            if len(hits) != 1:
                names = [r.get("name") for r in account.map_filters()]
                raise ValueError("Name one saved SiftMap filter. " + (", ".join(str(n) for n in names) or "None saved."))
            filter_id = hits[0]["id"]
        return account.map_filter(filter_id)
    if action == "keys":
        return {"keys": account.map_filter_keys()}
    if action == "search":
        data = _filter_data(args)
        query = {"filters": data.get("filters") or {}, "addresses": data.get("addresses") or []}
        limit = min(int(args.get("limit") or 10), 25)
        found = account.map_search(query, limit=limit)
        found["note"] = (
            "These are SiftMap search rows, not a CSV download. "
            "The published API has no SiftMap export file. Adding matches to the account is a separate spend."
        )
        return found
    if action == "create":
        name = str(args.get("name") or args.get("title") or "").strip()
        if not name:
            raise ValueError("Pass name.")
        data = _filter_data(args)
        auto_add = _flag(args.get("auto_add"))
        payload = _library().accepted("create-map-filter", {
            **args, "name": name, "filter_data": data, "auto_add": auto_add,
        })
        return account.run("create-map-filter", payload, commit=commit, confirm=confirm)
    if action == "update":
        filter_id = args.get("filter_id") or args.get("id")
        if not filter_id:
            raise ValueError("Pass filter_id.")
        fields = _obj(args.get("fields"), "fields")
        if args.get("filter_data") or args.get("filters"):
            fields["filter_data"] = _filter_data(args)
        if args.get("name"):
            fields["name"] = str(args["name"])
        for key, value in args.items():
            if key not in {"filter_id", "id", "name", "fields", "filter_data", "filters", "addresses", "action", "commit", "confirm"} and value not in (None, ""):
                fields.setdefault(key, value)
        if not fields:
            raise ValueError("Pass fields to change.")
        return account.run("update-map-filter", {"filter_id": filter_id, "fields": fields}, commit=commit, confirm=confirm)
    if action == "delete":
        filter_id = args.get("filter_id") or args.get("id")
        if not filter_id:
            raise ValueError("Pass filter_id.")
        return account.run("delete-map-filter", {"filter_id": filter_id}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def main(argv: list[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    commit = "--commit" in words
    words = [w for w in words if w != "--commit"]
    if not words:
        print(__doc__)
        return 1
    args = dict(w.split("=", 1) for w in words[1:] if "=" in w)
    args["action"] = words[0]
    args["commit"] = commit
    out = run(args)
    print(json.dumps(out, indent=1, default=str))
    return 0 if out.get("ok") else int(out.get("exit_code") or 1)


if __name__ == "__main__":
    raise SystemExit(main())
