"""Records filter-preset folders and presets. Preview until commit.

    python Skills/operations/records-filter-presets/scripts/records_presets.py folders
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


def _fold(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _presets(value: Any) -> list[dict]:
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list):
        raise ValueError("presets must be a list of {title, must}.")
    out = []
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("Each preset needs title and must.")
        title = str(row.get("title") or "").strip()
        must = row.get("must") or row.get("filters") or {}
        if isinstance(must, str):
            must = json.loads(must)
        if not title or not isinstance(must, dict) or not must:
            raise ValueError("Each preset needs title and must.")
        out.append({"title": title, "must": must})
    return out


def _folder_hit(folders: list[dict], title: str) -> dict | None:
    needle = _fold(title)
    hits = [f for f in folders if _fold(f.get("title")) == needle]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        loose = [f for f in folders if needle in _fold(f.get("title")) or _fold(f.get("title")) in needle]
        if len(loose) == 1:
            return loose[0]
    return None


def _preset_map(rows: list[dict]) -> dict[str, dict]:
    return {_fold(r.get("title")): r for r in rows if r.get("title")}


def _titles_in(must: dict, keys: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for key in keys:
        found.extend(must.get(key) or [])
    must_not = must.get("must_not") or {}
    for key in keys:
        found.extend(must_not.get(key) or [])
    return [str(title) for title in found if title]


def _custom_list_exists(account, title: str) -> bool:
    needle = _fold(title)
    return any(_fold(row.get("title")) == needle for row in account.lists())


def _missing_titles(account, kind: str, titles: list[str]) -> list[str]:
    missing = []
    for title in titles:
        if kind == "list":
            if not _custom_list_exists(account, title):
                missing.append(title)
            continue
        try:
            account.resolve(kind, title, exact=True)
        except Exception as exc:
            if f"No {kind} titled" in str(exc):
                missing.append(title)
            else:
                raise
    return missing


def _count_must(account, must: dict) -> dict:
    ready, warning = account._filtered(must)
    count, _ = account._search(ready)
    out = {"count": count}
    if warning:
        out.update(warning)
    return out


def _inspect(account, folder: str, presets: list[dict]) -> dict:
    folders = account.filter_folders()
    hit = _folder_hit(folders, folder) if folder else None
    existing = account.filter_presets(hit["title"]) if hit else []
    by_title = _preset_map(existing)
    tag_titles: list[str] = []
    list_titles: list[str] = []
    for preset in presets:
        tag_titles.extend(_titles_in(preset["must"], ("any_tags", "all_tags")))
        list_titles.extend(_titles_in(preset["must"], ("any_lists", "all_lists")))
    missing_tags = _missing_titles(account, "tag", list(dict.fromkeys(tag_titles)))
    missing_lists = _missing_titles(account, "list", list(dict.fromkeys(list_titles)))
    blocked = bool(missing_tags or missing_lists)
    rows = []
    for preset in presets:
        row = {"title": preset["title"], "must": preset["must"]}
        found = by_title.get(_fold(preset["title"]))
        if found:
            row["status"] = "already_there"
            row["uuid"] = found.get("uuid")
        else:
            row["status"] = "missing"
            if not blocked:
                try:
                    row.update(_count_must(account, preset["must"]))
                except Exception as exc:
                    row["status"] = "blocked"
                    row["error"] = str(exc)[:300]
        rows.append(row)
    extra = [p["title"] for p in existing if _fold(p.get("title")) not in {_fold(r["title"]) for r in rows}]
    next_step = "Nothing was sent. Show the operator the missing presets, then apply after they say yes."
    if missing_tags or missing_lists:
        next_step = (
            "Create the missing tags or lists first, then plan again. "
            "Missing tags: " + (", ".join(missing_tags) or "none") + ". "
            "Missing lists: " + (", ".join(missing_lists) or "none") + "."
        )
    return {
        "folder": folder,
        "folder_exists": bool(hit),
        "folder_title": hit["title"] if hit else folder,
        "existing_presets": [p["title"] for p in existing],
        "extra_presets": extra,
        "missing_tags": missing_tags,
        "missing_lists": missing_lists,
        "presets": rows,
        "to_create": [r["title"] for r in rows if r["status"] == "missing"],
        "next": next_step,
    }


class PartialApply(Exception):
    """A committed apply that stopped after some writes landed. `report` says which."""

    def __init__(self, report: dict):
        super().__init__(report.get("reason") or "apply stopped partway")
        self.report = report


def _preview_write(account, action: str, args: dict, *, commit: bool, confirm: str) -> dict:
    return account.run(action, args, commit=commit, confirm=confirm)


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
    except PartialApply as exc:
        return {"ok": False, "exit_code": 1, "error": "Apply stopped partway. Some changes are already in DataSift.",
                "partial": exc.report, "portal": lib.PORTAL_URL}
    except lib.DataSiftAuthError as exc:
        return {"ok": False, "exit_code": 2, "error": str(exc)}
    except (lib.CRMError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return {"ok": False, "exit_code": 1, "error": str(exc), "portal": lib.PORTAL_URL}
    return {"ok": True, "exit_code": 0, "action": action, "result": result}


def _actions() -> list[str]:
    return [
        "folders", "presets", "show", "check", "count", "plan",
        "create-folder", "create-preset", "apply", "update-preset", "delete-preset",
    ]


def _dispatch(account, action: str, args: dict, *, commit: bool, confirm: str) -> Any:
    if action == "folders":
        return account.filter_folders()
    if action == "presets":
        return account.filter_presets(str(args.get("folder") or ""))
    if action == "show":
        preset = str(args.get("preset") or args.get("title") or "")
        if not preset:
            raise ValueError("Pass preset.")
        return account.filter_preset(preset)
    if action == "check":
        return account.check_filter(_obj(args.get("must") or args.get("filters"), "must"))
    if action == "count":
        return account.record_count(_obj(args.get("must") or args.get("filters"), "must"))
    if action == "plan":
        folder = str(args.get("folder") or "").strip()
        presets = _presets(args.get("presets"))
        if not folder:
            raise ValueError("Pass folder.")
        if not presets and args.get("title") and (args.get("must") or args.get("filters")):
            presets = _presets([{"title": args.get("title"), "must": args.get("must") or args.get("filters")}])
        return _inspect(account, folder, presets)
    if action == "create-folder":
        title = str(args.get("title") or args.get("folder") or "").strip()
        if not title:
            raise ValueError("Pass title.")
        return _preview_write(
            account, "create-filter-folder", _library().accepted("create-filter-folder", {**args, "title": title}),
            commit=commit, confirm=confirm,
        )
    if action == "create-preset":
        folder = str(args.get("folder") or "").strip()
        title = str(args.get("title") or "").strip()
        must = _obj(args.get("must") or args.get("filters"), "must")
        if not folder or not title or not must:
            raise ValueError("Pass folder, title, and must.")
        checked = account.check_filter(must)
        preview = _preview_write(
            account, "create-filter-preset",
            _library().accepted("create-filter-preset", {**args, "folder": folder, "title": title, "must": must}),
            commit=commit, confirm=confirm,
        )
        return {"check": checked, "write": preview}
    if action in {"apply", "apply-plan"}:
        folder = str(args.get("folder") or "").strip()
        presets = _presets(args.get("presets"))
        if not folder or not presets:
            raise ValueError("Pass folder and presets.")
        planned = _inspect(account, folder, presets)
        if planned["missing_tags"] or planned["missing_lists"]:
            raise ValueError(planned["next"])
        blocked = [r for r in planned["presets"] if r.get("status") == "blocked"]
        if blocked:
            details = "; ".join(f"{r['title']}: {r.get('error') or 'blocked'}" for r in blocked)
            raise ValueError(f"Plan blocked before writing. Fix or retry: {details}")
        writes = []
        folder_name = planned["folder"] if not planned["folder_exists"] else planned["folder_title"]
        todo = [r["title"] for r in planned["presets"] if r["status"] == "missing"]
        progress = {"folder": folder_name, "folder_created": False, "created": [],
                    "skipped": [r["title"] for r in planned["presets"] if r["status"] == "already_there"]}

        def _write(label: str, action_name: str, body: dict) -> None:
            try:
                writes.append(_preview_write(account, action_name, body, commit=commit, confirm=confirm))
            except Exception as exc:
                if not commit:
                    raise
                left = [t for t in todo if t not in progress["created"] and t != label]
                ambiguous = getattr(exc, "uncertain", False) or isinstance(exc, (TimeoutError, ConnectionError, OSError))
                outcome = "uncertain" if ambiguous else "failed"
                raise PartialApply({
                    **progress, outcome: label, "reason": str(exc)[:300], "not_attempted": left,
                    "next": ("Check DataSift for the uncertain item. " if outcome == "uncertain" else "")
                    + "Run apply again: it rechecks the folder and presets and creates only what is missing.",
                }) from exc

        if not planned["folder_exists"]:
            _write(f"folder {folder_name}", "create-filter-folder", {"title": planned["folder"]})
            progress["folder_created"] = commit
        created = []
        for row in planned["presets"]:
            if row["status"] != "missing":
                continue
            if planned["folder_exists"] or commit:
                _write(row["title"], "create-filter-preset", _library().accepted("create-filter-preset", {
                    "folder": folder_name, "title": row["title"], "must": row["must"],
                }))
                if commit:
                    progress["created"].append(row["title"])
            else:
                writes.append({
                    "commit": False, "risk": "write", "method": "POST",
                    "path": "/api/internal/filter-preset/",
                    "body": {"title": row["title"], "folder": folder_name, "must": row["must"]},
                    "next": "Folder is new. Preview the presets after the folder exists, or commit this plan to create both.",
                })
            created.append(row["title"])
        return {
            "folder": folder_name,
            "created": created if commit else [],
            "would_create": created,
            "skipped": [r["title"] for r in planned["presets"] if r["status"] == "already_there"],
            "writes": writes,
            "commit": commit,
            "next": None if commit else "Nothing was sent. Show the operator, then send the same call with commit true.",
        }
    if action == "update-preset":
        preset = str(args.get("preset") or "").strip()
        if not preset:
            raise ValueError("Pass preset.")
        payload = {"preset": preset}
        if args.get("title"):
            payload["title"] = str(args["title"])
        if args.get("must") or args.get("filters"):
            payload["must"] = _obj(args.get("must") or args.get("filters"), "must")
        payload = _library().accepted("update-filter-preset", {**args, **payload, "preset": preset})
        return _preview_write(account, "update-filter-preset", payload, commit=commit, confirm=confirm)
    if action == "delete-preset":
        preset = str(args.get("preset") or args.get("title") or "").strip()
        if not preset:
            raise ValueError("Pass preset.")
        return _preview_write(account, "delete-filter-preset", {"preset": preset}, commit=commit, confirm=confirm)
    raise ValueError(f"Unknown action '{action}'. Use one of: {', '.join(_actions())}")


def selftest() -> dict:
    rows = _presets([
        {"title": "Call Attempt 1", "must": {"predictivecall_attempts": [1, 1]}},
        {"title": "Ready for SMS", "must": {"predictivecall_attempts": [3, 3], "sms_attempts": [0, 0]}},
    ])
    assert rows[1]["must"]["sms_attempts"] == [0, 0]
    tags = _titles_in({"all_tags": ["X"], "must_not": {"any_tags": ["Do Not Market"]}}, ("any_tags", "all_tags"))
    assert tags == ["X", "Do Not Market"]
    return {"ok": True, "presets": len(rows)}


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
