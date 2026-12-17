#!/usr/bin/env python3
"""
stamp_dataflik.py — for every record on the Lead Management SiftLine board,
ensure a `dataflik_id` is set on the CRM record. If missing, resolve via
SiftMap autocomplete by address, PATCH it onto the CRM record, and add a
`DataFlik ID Added` tag so Tyler can audit the work in SiftMap.

Resumable: writes per-record results to a JSON cache as it goes. Re-running
skips records already processed.

Default: DRY RUN. Pass --execute to actually hit the API.
"""
from __future__ import annotations
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                     # noqa: E402
from crm_filters import CRMFilters                # noqa: E402
from siftmap_api import SiftMapClient             # noqa: E402
from throttle import Throttle                     # noqa: E402

# Default to Lead Management. Override via --board.
BOARDS = {
    "lm":   "70d71cb7-b2c0-412b-887c-9d172f32c35d",
    "acq":  "673ad17b-5e83-437a-98b5-60f06b0acaac",
}
LM_BOARD_ID = BOARDS["lm"]   # backwards-compatible default
TAG_NAME = "DataFlik ID Added"
CACHE_FOR_BOARD = {
    "lm":  "/tmp/stamp_dataflik_progress.json",
    "acq": "/tmp/stamp_dataflik_acq_progress.json",
}
CACHE = Path(CACHE_FOR_BOARD["lm"])    # mutated in main()

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
sm  = SiftMapClient(throttle=Throttle(min_ms=0, max_ms=0))
cf  = CRMFilters()


def load_progress() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    return {}


def save_progress(d: dict) -> None:
    CACHE.write_text(json.dumps(d))


def resolve_dataflik_via_autocomplete(rec: dict) -> Optional[int]:
    """Run autocomplete using the property's address and pick the best match."""
    addr = rec.get("address") or {}
    street = (addr.get("street") or "").strip()
    city   = (addr.get("city") or "").strip()
    state  = (addr.get("state") or "").strip()
    postal = (addr.get("postal_code") or "").split("-")[0].strip()
    if not street:
        return None

    queries = [
        f"{street} {city} {state} {postal}".strip(),
        f"{street} {city} {state}".strip(),
        f"{street} {postal}".strip(),
        street,
    ]
    target_first_token = street.split()[0].lower() if street else ""
    for q in queries:
        try:
            hits = sm.autocomplete(q, limit=5)
        except Exception:
            continue
        if not hits:
            continue
        # Prefer hits whose street starts with the same token AND zip matches
        for h in hits:
            ha = (h.get("address") or "").lower()
            hz = (h.get("zip") or h.get("postal_code") or "").split("-")[0].strip()
            if target_first_token in ha and (not postal or postal == hz):
                return h.get("id") or h.get("dataflik_id")
        # Fallback: first hit
        return hits[0].get("id") or hits[0].get("dataflik_id")
    return None


def list_board_records(board_uuid: str, *, limit_per_page: int = 100) -> list[dict]:
    """Enumerate every record on a SiftLine board."""
    out: list[dict] = []
    offset = 0
    while True:
        resp = cf.apply_filter(
            {"any_boards": [board_uuid]},
            limit=limit_per_page, offset=offset,
        )
        results = resp.get("results") or resp.get("data") or []
        out.extend(results)
        total = resp.get("total") or resp.get("count") or len(out)
        if len(out) >= total or not results:
            break
        offset += limit_per_page
    return out


# Backwards-compatible alias
def list_lm_records(*, limit_per_page: int = 100) -> list[dict]:
    return list_board_records(LM_BOARD_ID, limit_per_page=limit_per_page)


def stamp_one(rec: dict, execute: bool) -> dict:
    """Process one record. Returns a result dict."""
    uuid = rec["uuid"]
    out = {"uuid": uuid, "status": rec.get("status"),
           "address": (rec.get("address") or {}).get("street"),
           "had_dataflik": False, "resolved": None, "wrote": False, "tagged": False,
           "error": None}

    # Pull current detail (the search-row shape doesn't include dataflik_id reliably)
    try:
        full = crm.get_record(uuid)
    except Exception as e:
        out["error"] = f"get_record: {type(e).__name__}: {str(e)[:80]}"
        return out
    existing = full.get("dataflik_id")
    if existing:
        out["had_dataflik"] = True
        out["resolved"] = existing
        return out  # nothing to do — already set

    # Resolve via autocomplete
    df = resolve_dataflik_via_autocomplete(full)
    if not df:
        out["error"] = "autocomplete_failed"
        return out
    out["resolved"] = df

    if not execute:
        return out

    # PATCH dataflik_id + add tag in one call (Tyler's PATCH endpoint takes both)
    try:
        crm._request(
            f"/api/internal/property/{uuid}/",
            method="PATCH",
            body={"dataflik_id": str(df), "tags_add": [TAG_NAME]},
        )
        out["wrote"] = True
        out["tagged"] = True
    except Exception as e:
        out["error"] = f"patch: {type(e).__name__}: {str(e)[:80]}"
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--execute", action="store_true",
                   help="Actually hit the API (default: dry run)")
    p.add_argument("--workers", type=int, default=24)
    p.add_argument("--board", default="lm", choices=list(BOARDS),
                   help="Which board to stamp: 'lm' (default) or 'acq'")
    args = p.parse_args()

    board_uuid = BOARDS[args.board]
    global CACHE
    CACHE = Path(CACHE_FOR_BOARD[args.board])

    print(f"Mode: {'EXECUTE' if args.execute else 'DRY RUN'}")
    print(f"Board: {args.board}  ({board_uuid})")
    print(f"Cache: {CACHE}\n")

    print(f"Enumerating {args.board.upper()} board records…")
    records = list_board_records(board_uuid)
    print(f"  Got {len(records)} record(s)")

    progress = load_progress()
    todo = [r for r in records if r["uuid"] not in progress]
    print(f"  Already processed: {len(progress)}.  TODO: {len(todo)}\n")

    if todo:
        done = 0
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(stamp_one, r, args.execute): r for r in todo}
            for fut in as_completed(futures):
                try:
                    res = fut.result()
                except Exception as e:
                    res = {"error": f"top: {e}"}
                progress[res.get("uuid", "unknown")] = res
                done += 1
                if done % 25 == 0:
                    save_progress(progress)
                    print(f"  …{done}/{len(todo)} done", flush=True)
        save_progress(progress)
        print(f"\nProcessed {done} records this run.")

    # Tally
    had = wrote = tagged = no_resolve = errors = 0
    for r in progress.values():
        if r.get("had_dataflik"): had += 1
        elif r.get("wrote"):       wrote += 1
        elif r.get("error") == "autocomplete_failed": no_resolve += 1
        elif r.get("error"):       errors += 1
        if r.get("tagged"):        tagged += 1

    print("\nFinal tally:")
    print(f"  had dataflik_id already:  {had}")
    print(f"  resolved + wrote new:     {wrote}")
    print(f"  tagged with '{TAG_NAME}': {tagged}")
    print(f"  autocomplete failed:      {no_resolve}")
    print(f"  other errors:             {errors}")
    print(f"  total cached:             {len(progress)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
