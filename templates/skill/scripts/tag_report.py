"""The account's biggest property tags. Read-only; the template every new skill script copies.

    python Skills/<category>/<skill>/scripts/tag_report.py --limit 5
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _library():
    """clients/datasift_account.py, found by walking up from this file (works installed or canonical)."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "clients" / "datasift_account.py").is_file():
            clients = str(parent / "clients")
            if clients not in sys.path:
                sys.path.insert(0, clients)
            import datasift_account

            return datasift_account
    raise RuntimeError("clients/datasift_account.py is not in a parent folder")


def report(account, search: str = "", limit: int = 10) -> dict:
    """The math lives here so the model never retypes a number."""
    limit = max(1, min(int(limit or 10), 25))
    tags = account.tags(search)
    top = sorted(tags, key=lambda t: -(t.get("records") or 0))[:limit]
    return {
        "ok": True,
        "exit_code": 0,
        "search": search,
        "total_tags": len(tags),
        "tags": [{"title": t.get("title"), "records": t.get("records") or 0} for t in top],
    }


def run_safely(search: str = "", limit: int = 10, *, account=None) -> dict:
    """Never raises: a failed read comes back as ok false so the agent can say it didn't run."""
    try:
        lib = _library()
        account = account or lib.Account()
        return report(account, search, limit)
    except Exception as exc:  # noqa: BLE001 - every failure is reported, not raised
        return {"ok": False, "exit_code": 1, "error": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--search", default="")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    result = run_safely(args.search, args.limit)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
