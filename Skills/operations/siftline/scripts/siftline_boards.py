"""SiftLine boards and phases. Preview until commit.

    python Skills/operations/siftline/scripts/siftline_boards.py boards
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
        "boards", "columns", "create-board", "rename-board",
        "create-column", "rename-column", "delete-column",
    ]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "boards":
        return account.siftline()
    if action == "columns":
        board = str(args.get("board") or args.get("title") or "").strip()
        if not board:
            raise ValueError("Pass board.")
        title, phases = account.board_phases(board)
        return {"board": title, "columns": phases}
    if action == "create-board":
        title = str(args.get("title") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        return account.run("create-board", _library().accepted("create-board", {**args, "title": title}),
                           commit=commit, confirm=confirm)
    if action == "rename-board":
        board = str(args.get("board") or "").strip()
        title = str(args.get("new_title") or args.get("title") or "").strip()
        if not board or not title:
            raise ValueError("Pass board and new_title.")
        return account.run("update-board", _library().accepted("update-board", {**args, "board": board, "title": title}),
                           commit=commit, confirm=confirm)
    if action == "create-column":
        board = str(args.get("board") or "").strip()
        title = str(args.get("title") or "").strip()
        if not board or not title:
            raise ValueError("Pass board and title.")
        payload = _library().accepted("create-column", {**args, "board": board, "title": title})
        return account.run("create-column", payload, commit=commit, confirm=confirm)
    if action == "rename-column":
        board = str(args.get("board") or "").strip()
        column = str(args.get("column") or "").strip()
        title = str(args.get("new_title") or args.get("title") or "").strip()
        if not board or not column or not title:
            raise ValueError("Pass board, column, and new_title.")
        payload = _library().accepted("update-column", {**args, "board": board, "column": column, "title": title})
        return account.run("update-column", payload, commit=commit, confirm=confirm)
    if action == "delete-column":
        board = str(args.get("board") or "").strip()
        column = str(args.get("column") or args.get("title") or "").strip()
        if not board or not column:
            raise ValueError("Pass board and column.")
        return account.run("delete-column", {"board": board, "column": column}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    assert "create-column" in _actions()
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
