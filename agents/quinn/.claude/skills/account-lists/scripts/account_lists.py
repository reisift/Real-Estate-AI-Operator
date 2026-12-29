"""Custom lists and list folders. Preview until commit. System lists are read-only.

    python Skills/operations/account-lists/scripts/account_lists.py lists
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


def _many(value: Any) -> list[str]:
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            parsed = json.loads(text)
            return [str(v).strip() for v in parsed if str(v).strip()]
        return [part.strip() for part in text.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()]


def _fold(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _custom_exists(account, title: str) -> bool:
    needle = _fold(title)
    return any(_fold(row.get("title")) == needle for row in account.lists())


def _system(account, title: str) -> bool:
    try:
        account.resolve_system_list(title)
        return True
    except Exception:
        return False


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
    return ["lists", "system-lists", "folders", "create", "create-folder", "ensure", "rename", "delete"]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "lists":
        return account.lists(str(args.get("search") or ""), folder=str(args.get("folder") or ""))
    if action == "system-lists":
        return account.system_lists(str(args.get("search") or ""))
    if action == "folders":
        return account.list_folders()
    if action == "create":
        title = str(args.get("title") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        if _custom_exists(account, title):
            raise ValueError(f"Custom list {title} is already on the account.")
        return account.run("create-list", _library().accepted("create-list", {**args, "title": title}),
                           commit=commit, confirm=confirm)
    if action == "create-folder":
        title = str(args.get("title") or args.get("folder") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        return account.run("create-list-folder", {"title": title}, commit=commit, confirm=confirm)
    if action == "ensure":
        titles = _many(args.get("titles") or args.get("lists") or args.get("title"))
        if not titles:
            raise ValueError("Pass titles.")
        folder = str(args.get("folder") or "")
        rows = []
        for title in titles:
            also_system = _system(account, title)
            if _custom_exists(account, title):
                rows.append({"title": title, "status": "already_there", "also_system_list": also_system})
            else:
                write = account.run(
                    "create-list", _library().accepted("create-list", {**args, "title": title, "folder": folder}),
                    commit=commit, confirm=confirm,
                )
                rows.append({
                    "title": title,
                    "status": "created" if commit else "would_create",
                    "also_system_list": also_system,
                    "write": write,
                })
        return {
            "lists": rows,
            "created": [r["title"] for r in rows if r["status"] == "created"],
            "would_create": [r["title"] for r in rows if r["status"] == "would_create"],
            "already_there": [r["title"] for r in rows if r["status"] == "already_there"],
            "also_system_list": [r["title"] for r in rows if r.get("also_system_list")],
            "commit": commit,
            "next": None if commit else "Nothing was sent. Show the operator, then send the same call with commit true.",
        }
    if action == "rename":
        name = str(args.get("list") or args.get("title") or "").strip()
        title = str(args.get("new_title") or args.get("rename") or "").strip()
        if not name or not title:
            raise ValueError("Pass list and new_title.")
        return account.run("rename-list", {"list": name, "title": title}, commit=commit, confirm=confirm)
    if action == "delete":
        name = str(args.get("list") or args.get("title") or "").strip()
        if not name:
            raise ValueError("Pass list.")
        return account.run("delete-list", {"list": name}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    assert _many("Daily Sprint, Dream 100") == ["Daily Sprint", "Dream 100"]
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
