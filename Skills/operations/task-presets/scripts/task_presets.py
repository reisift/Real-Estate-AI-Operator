"""Task preset groups and task presets. Preview until commit.

    python Skills/operations/task-presets/scripts/task_presets.py presets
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
        "groups", "presets", "show", "create-group", "create-preset",
        "update-preset", "delete-preset", "rename-group", "delete-group",
    ]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "groups":
        return [{"uuid": r.get("uuid"), "title": r.get("title")} for r in account._index("task group")]
    if action == "presets":
        rows = account.task_presets()
        group = str(args.get("group") or "").strip()
        if group:
            rows = [r for r in rows if str(r.get("group") or "").lower() == group.lower()]
        return rows
    if action == "show":
        preset = str(args.get("preset") or args.get("title") or "").strip()
        if not preset:
            raise ValueError("Pass preset.")
        return account.task_preset(preset)
    if action == "create-group":
        title = str(args.get("title") or args.get("group") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        return account.run("create-task-group", {"title": title}, commit=commit, confirm=confirm)
    if action == "create-preset":
        title = str(args.get("title") or "").strip()
        group = str(args.get("group") or "").strip()
        if not title or not group:
            raise ValueError("Pass title and group.")
        payload = {
            "title": title,
            "group": group,
            "order": args.get("order"),
            "notes": str(args.get("notes") or ""),
            "skip_weekends": args.get("skip_weekends"),
            "all_day": args.get("all_day"),
        }
        return account.run("create-task-preset", payload, commit=commit, confirm=confirm)
    if action == "update-preset":
        preset = str(args.get("preset") or "").strip()
        fields = _obj(args.get("fields"), "fields")
        if args.get("title"):
            fields["title"] = str(args["title"])
        if args.get("notes") is not None:
            fields["notes"] = str(args.get("notes") or "")
        if not preset or not fields:
            raise ValueError("Pass preset and fields to change.")
        return account.run("update-task-preset", {"preset": preset, "fields": fields}, commit=commit, confirm=confirm)
    if action == "delete-preset":
        preset = str(args.get("preset") or args.get("title") or "").strip()
        if not preset:
            raise ValueError("Pass preset.")
        return account.run("delete-task-preset", {"preset": preset}, commit=commit, confirm=confirm)
    if action == "rename-group":
        group = str(args.get("group") or args.get("title") or "").strip()
        title = str(args.get("new_title") or args.get("rename") or "").strip()
        if not group or not title:
            raise ValueError("Pass group and new_title.")
        return account.run("rename-task-group", {"group": group, "title": title}, commit=commit, confirm=confirm)
    if action == "delete-group":
        group = str(args.get("group") or args.get("title") or "").strip()
        if not group:
            raise ValueError("Pass group.")
        return account.run("delete-task-group", {"group": group}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    assert "create-preset" in _actions()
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
