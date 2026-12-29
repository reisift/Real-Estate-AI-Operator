"""Quinn's account tool. A thin layer: every function lives in clients/datasift_account.py.

To give Quinn something new, add a method with @action there. It shows up here by itself.
"""
from __future__ import annotations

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


def menu() -> str:
    return _library().menu()


def run(
    action: str,
    *,
    commit: bool = False,
    confirm: str = "",
    detail_opens_per_pull: int | None = None,
    **args: Any,
) -> dict:
    lib = _library()
    if isinstance(commit, str):
        commit = commit.strip().lower() in ("1", "true", "yes")
    try:
        result = lib.Account().run(
            action,
            args,
            commit=bool(commit),
            confirm=confirm,
            detail_opens_per_pull=detail_opens_per_pull,
        )
    except lib.DataSiftAuthError as exc:
        return {"ok": False, "exit_code": 2, "error": str(exc)}
    except (lib.CRMError, ValueError, TypeError) as exc:
        return {"ok": False, "exit_code": 1, "error": str(exc), "portal": lib.PORTAL_URL}
    return {"ok": True, "exit_code": 0, "result": result}
