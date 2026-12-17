#!/usr/bin/env python3
"""
enrich_all_leads.py — pull all LM + Acq leads with full address + SiftMap AI
scores + equity. Resumable; safe to re-run.

Output: /tmp/all_leads_with_ai.json
"""
from __future__ import annotations
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
CLIENTS = HERE.parents[4] / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                  # noqa: E402
from crm_filters import CRMFilters             # noqa: E402
from siftmap_api import SiftMapClient          # noqa: E402
from throttle import Throttle                  # noqa: E402

LM = "70d71cb7-b2c0-412b-887c-9d172f32c35d"
ACQ = "673ad17b-5e83-437a-98b5-60f06b0acaac"
CACHE = Path("/tmp/all_leads_with_ai.json")

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
sm  = SiftMapClient(throttle=Throttle(min_ms=0, max_ms=0))
cf  = CRMFilters()


def load_cache() -> dict:
    if CACHE.exists():
        d = json.loads(CACHE.read_text())
        return {r["uuid"]: r for r in d}
    return {}


def save_cache(d: dict) -> None:
    CACHE.write_text(json.dumps(list(d.values()), default=str))


def step_a_basic_records(cache: dict) -> dict:
    """Pull basic records from board search. Cheap call."""
    print("Step A: pulling LM + Acq records (basic)…")
    boards_seen = {}
    for board, name in [(LM,"LM"),(ACQ,"Acq")]:
        offset = 0
        while True:
            r = cf.apply_filter({"any_boards":[board]}, limit=200, offset=offset)
            rows = r.get("results") or []
            for rec in rows:
                uuid = rec["uuid"]
                if uuid not in boards_seen:
                    boards_seen[uuid] = []
                if name not in boards_seen[uuid]:
                    boards_seen[uuid].append(name)
            total = r.get("count") or len(rows)
            cur = sum(1 for u, b in boards_seen.items() if name in b)
            if cur >= total or not rows: break
            offset += 200

    # Merge into cache
    for uuid, boards in boards_seen.items():
        if uuid not in cache:
            cache[uuid] = {"uuid": uuid, "boards": boards}
        else:
            cache[uuid]["boards"] = boards
    print(f"  Records on LM+Acq: {len(boards_seen)}")
    return cache


def step_b_full_records(cache: dict) -> dict:
    """For records missing county/zip/dataflik, fetch full record. Resumable."""
    todo = [r for r in cache.values()
            if r.get("county") is None and r.get("_full_attempted") != True]
    print(f"Step B: fetching {len(todo)} full records…")

    def fetch(rec):
        try:
            full = crm.get_record(rec["uuid"])
        except Exception as e:
            return rec["uuid"], None, str(e)[:80]
        addr = full.get("address") or {}
        return rec["uuid"], {
            "street": addr.get("street"),
            "county": addr.get("county"),
            "zip": (addr.get("postal_code","") or "").split("-")[0].strip(),
            "neighborhood": full.get("neighborhood"),
            "status": full.get("status"),
            "dataflik_id": full.get("dataflik_id"),
        }, None

    done = 0
    with ThreadPoolExecutor(max_workers=24) as pool:
        for fut in as_completed([pool.submit(fetch, r) for r in todo]):
            uuid, data, err = fut.result()
            cache[uuid]["_full_attempted"] = True
            if data:
                cache[uuid].update(data)
            else:
                cache[uuid]["_error"] = err
            done += 1
            if done % 50 == 0:
                save_cache(cache)
                print(f"  …{done}/{len(todo)}", flush=True)
    save_cache(cache)
    print(f"  Done: {done} records")
    return cache


def step_c_sift_enrich(cache: dict) -> dict:
    """Batch-pull AI scores + equity from SiftMap for any record without scores."""
    todo = [r for r in cache.values()
            if r.get("dataflik_id") and r.get("investor_off_market_score") is None
            and r.get("_sift_attempted") != True]
    ids = [str(r["dataflik_id"]) for r in todo]
    print(f"Step C: SiftMap batch enriching {len(ids)} records…")

    sm_data = {}
    CHUNK = 50
    for i in range(0, len(ids), CHUNK):
        batch = ids[i:i+CHUNK]
        try:
            resp = sm.search_by_ids(batch)
        except Exception as e:
            print(f"  batch {i} error: {e}")
            continue
        for row in resp.get("data") or []:
            sm_data[str(row.get("id"))] = {
                "investor_off_market_score": row.get("investor_off_market_score"),
                "investor_on_market_score":  row.get("investor_on_market_score"),
                "realtor_score":             row.get("realtor_score"),
                "equity_percent":            row.get("equityPercent"),
            }

    for r in todo:
        df = str(r["dataflik_id"])
        r["_sift_attempted"] = True
        if df in sm_data:
            r.update(sm_data[df])
    save_cache(cache)
    print(f"  Got SiftMap data for {len(sm_data)} records")
    return cache


def main() -> int:
    cache = load_cache()
    cache = step_a_basic_records(cache)
    save_cache(cache)
    cache = step_b_full_records(cache)
    cache = step_c_sift_enrich(cache)

    # Final tally
    total = len(cache)
    have_score = sum(1 for r in cache.values() if r.get("investor_off_market_score") is not None)
    print(f"\nFinal: {total} records, {have_score} with off-market AI score")
    return 0


if __name__ == "__main__":
    sys.exit(main())
