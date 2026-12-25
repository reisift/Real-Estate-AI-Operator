"""Sequence folders and sequences. Preview until commit.

    python Skills/operations/sequences/scripts/account_sequences.py sequences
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
        "folders", "sequences", "show", "catalog", "create-folder",
        "create", "update", "turn-on", "turn-off", "delete",
    ]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "folders":
        return account.sequence_folders()
    if action == "sequences":
        return account.sequences(str(args.get("folder") or ""))
    if action == "show":
        sequence = str(args.get("sequence") or args.get("title") or "").strip()
        if not sequence:
            raise ValueError("Pass sequence.")
        return account.sequence(sequence)
    if action == "catalog":
        return account.sequence_catalog()
    if action == "create-folder":
        title = str(args.get("title") or args.get("folder") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        return account.run("create-sequence-folder", {"title": title}, commit=commit, confirm=confirm)
    if action == "create":
        title = str(args.get("title") or "").strip()
        trigger = str(args.get("trigger") or "").strip()
        folder = str(args.get("folder") or "").strip()
        if not title or not trigger or not folder:
            raise ValueError("Pass title, trigger, and folder.")
        payload = _library().accepted("create-sequence", {
            **args, "title": title, "trigger": trigger, "folder": folder,
            "is_active": False if args.get("is_active") in (None, "") else _flag(args.get("is_active")),
        })
        return account.run("create-sequence", payload, commit=commit, confirm=confirm)
    if action == "update":
        sequence = str(args.get("sequence") or args.get("title") or "").strip()
        fields = _obj(args.get("fields"), "fields")
        for key, value in args.items():
            if key not in {"sequence", "title", "fields", "action", "commit", "confirm"} and value not in (None, ""):
                fields.setdefault(key, value)
        if not sequence or not fields:
            raise ValueError("Pass sequence and fields.")
        return account.run("update-sequence", {"sequence": sequence, "fields": fields}, commit=commit, confirm=confirm)
    if action == "turn-on":
        sequence = str(args.get("sequence") or args.get("title") or "").strip()
        if not sequence:
            raise ValueError("Pass sequence.")
        return account.run("update-sequence", {"sequence": sequence, "fields": {"is_active": True}}, commit=commit, confirm=confirm)
    if action == "turn-off":
        sequence = str(args.get("sequence") or args.get("title") or "").strip()
        if not sequence:
            raise ValueError("Pass sequence.")
        return account.run("update-sequence", {"sequence": sequence, "fields": {"is_active": False}}, commit=commit, confirm=confirm)
    if action == "delete":
        sequence = str(args.get("sequence") or args.get("title") or "").strip()
        if not sequence:
            raise ValueError("Pass sequence.")
        return account.run("delete-sequence", {"sequence": sequence}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    assert "create" in _actions()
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
