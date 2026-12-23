"""Property statuses: list, create, turn on and off. Preview until commit.

    python Skills/operations/account-statuses/scripts/account_statuses.py statuses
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
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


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
    return ["statuses", "global-statuses", "create", "rename", "turn-on", "turn-off", "delete"]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "statuses":
        rows = account.property_statuses()
        if args.get("active_only"):
            rows = [r for r in rows if r.get("is_active")]
        return rows
    if action == "global-statuses":
        return account.statuses()
    if action == "create":
        title = str(args.get("title") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        payload = {"title": title, "is_active": True}
        if args.get("color"):
            payload["color"] = str(args.get("color"))
        return account.run("create-status", payload, commit=commit, confirm=confirm)
    if action == "rename":
        status = str(args.get("status") or args.get("title") or "").strip()
        title = str(args.get("new_title") or "").strip()
        if not status or not title:
            raise ValueError("Pass status and new_title.")
        payload = {"status": status, "title": title}
        if args.get("color"):
            payload["color"] = str(args.get("color"))
        return account.run("update-status", payload, commit=commit, confirm=confirm)
    if action == "turn-on":
        status = str(args.get("status") or args.get("title") or "").strip()
        if not status:
            raise ValueError("Pass status.")
        return account.run("update-status", {"status": status, "is_active": True}, commit=commit, confirm=confirm)
    if action == "turn-off":
        status = str(args.get("status") or args.get("title") or "").strip()
        if not status:
            raise ValueError("Pass status.")
        return account.run("update-status", {"status": status, "is_active": False}, commit=commit, confirm=confirm)
    if action == "delete":
        status = str(args.get("status") or args.get("title") or "").strip()
        if not status:
            raise ValueError("Pass status.")
        return account.run("delete-status", {"status": status}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    assert "turn-off" in _actions()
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
