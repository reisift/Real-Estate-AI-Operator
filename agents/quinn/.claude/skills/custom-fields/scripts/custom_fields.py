"""Custom field groups, fields, types, and options. Preview until commit.

    python Skills/operations/custom-fields/scripts/custom_fields.py groups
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
    return [
        "groups", "fields", "types", "create-group", "update-group",
        "create-field", "update-field", "add-option",
    ]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "groups":
        return account.custom_field_groups()
    if action == "fields":
        rows = account.custom_fields()
        group = str(args.get("group") or "").strip()
        if group:
            rows = [r for r in rows if str(r.get("group") or "").lower() == group.lower()]
        return rows
    if action == "types":
        return {
            "entity_type": "property",
            "field_types": list(_library().FIELD_TYPES),
            "select_types": ["select", "multiselect"],
            "create_field": _library().ACTIONS["create-custom-field"]["required"]
            + _library().ACTIONS["create-custom-field"]["optional"],
        }
    if action == "create-group":
        title = str(args.get("title") or args.get("group") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        return account.run("create-custom-field-group", {"title": title}, commit=commit, confirm=confirm)
    if action == "update-group":
        group = str(args.get("group") or args.get("title") or "").strip()
        fields = _obj(args.get("fields"), "fields")
        if args.get("new_title"):
            fields["label"] = str(args["new_title"])
        if args.get("is_active") is not None:
            fields["is_active"] = _flag(args.get("is_active"))
        for key, value in args.items():
            if key not in {"group", "title", "new_title", "fields", "action", "commit", "confirm"} and value not in (None, ""):
                fields.setdefault(key, value)
        if not group or not fields:
            raise ValueError("Pass group and fields to change.")
        return account.run("update-custom-field-group", {"group": group, "fields": fields}, commit=commit, confirm=confirm)
    if action == "create-field":
        label = str(args.get("label") or args.get("title") or "").strip()
        field_type = str(args.get("field_type") or "").strip()
        if not label or not field_type:
            raise ValueError("Pass label and field_type.")
        payload = _library().accepted("create-custom-field", {
            **args, "label": label, "field_type": field_type, "group": str(args.get("group") or ""),
        })
        return account.run("create-custom-field", payload, commit=commit, confirm=confirm)
    if action == "update-field":
        field = str(args.get("field") or args.get("label") or args.get("title") or "").strip()
        fields = _obj(args.get("fields"), "fields")
        if args.get("new_title"):
            fields["label"] = str(args["new_title"])
        for key, value in args.items():
            if key not in {"field", "label", "title", "new_title", "fields", "action", "commit", "confirm"} and value not in (None, ""):
                fields.setdefault(key, value)
        if not field or not fields:
            raise ValueError("Pass field and fields to change.")
        return account.run("update-custom-field", {"field_id": field, "fields": fields}, commit=commit, confirm=confirm)
    if action == "add-option":
        field = str(args.get("field") or args.get("label") or "").strip()
        option = str(args.get("option") or args.get("title") or "").strip()
        if not field or not option:
            raise ValueError("Pass field and option.")
        return account.run("add-field-option", {"field_id": field, "label": option}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    assert "create-field" in _actions()
    return {"ok": True}


def main(argv: list[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    if words == ["--selftest"]:
        print(json.dumps(selftest()))
        return 0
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
