#!/usr/bin/env python3
"""
enrich_needs_review.py — pull AI scores + distressors from SiftMap for every
Needs Review record, write the scores back to the CRM, and produce an
analysis CSV combining: current_status, prior_temperature, AI scores, and
active distressors.

Resumable: writes per-record results to a JSON cache as it goes. Re-running
skips already-enriched records.

Inputs:
  - audit CSV: lm-hygiene-2026-04-28-needs-review.csv
  - prior-temperature map: /tmp/make_offer_prev.json (from lookup_prev_status.py)

Outputs:
  - cache: /tmp/needs_review_enrich.json  (uuid → enrichment dict)
  - CSV:   Administrative/QA/Resources/audits/lm-hygiene-2026-04-28-needs-review-enriched.csv
"""
from __future__ import annotations
import csv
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
from siftmap_api import SiftMapClient             # noqa: E402
from throttle import Throttle                     # noqa: E402

CACHE = Path("/tmp/needs_review_enrich.json")
PREV_TEMP_FILE = Path("/tmp/make_offer_prev.json")
AUDIT_CSV = (FCRE_ROOT
             / "Administrative/QA/Resources/audits"
             / "lm-hygiene-2026-04-28-needs-review.csv")
OUT_CSV = (FCRE_ROOT
           / "Administrative/QA/Resources/audits"
           / "lm-hygiene-2026-04-28-needs-review-enriched.csv")

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
sm  = SiftMapClient(throttle=Throttle(min_ms=0, max_ms=0))


def load_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    return {}


def save_cache(d: dict) -> None:
    CACHE.write_text(json.dumps(d))


def active_distressors(distressor_data: Optional[dict]) -> list[str]:
    if not isinstance(distressor_data, dict):
        return []
    return [
        k.replace("is_", "").replace("_", " ")
        for k, v in distressor_data.items()
        if isinstance(v, dict) and v.get("is_active")
    ]


def resolve_dataflik_id(rec: dict) -> Optional[int]:
    """If CRM has dataflik_id, use it. Otherwise autocomplete by address."""
    if rec.get("dataflik_id"):
        return rec["dataflik_id"]
    addr = rec.get("address") or {}
    street = addr.get("street") or ""
    city = addr.get("city") or ""
    state = addr.get("state") or ""
    postal = addr.get("postal_code") or ""
    if not street:
        return None
    # Try a few queries from most-specific to least
    queries = [
        f"{street} {city} {state} {postal}".strip(),
        f"{street} {city} {state}".strip(),
        f"{street} {postal}".strip(),
        street,
    ]
    for q in queries:
        try:
            hits = sm.autocomplete(q, limit=5)
        except Exception:
            continue
        if not hits:
            continue
        # Prefer exact-match on street + zip
        target_street = street.lower().strip()
        target_zip = postal.split("-")[0].strip()
        for h in hits:
            ha = (h.get("address") or "").lower()
            hz = (h.get("zip") or h.get("postal_code") or "").split("-")[0].strip()
            if target_street.split()[0] in ha and (not target_zip or target_zip == hz):
                return h.get("id") or h.get("dataflik_id")
        # Fallback: just take the first hit
        return hits[0].get("id") or hits[0].get("dataflik_id")
    return None


def enrich_one(prop_uuid: str, write_back: bool) -> dict:
    """Fetch CRM detail → SiftMap detail (autocomplete fallback) → write AI scores back to CRM."""
    rec = crm.get_record(prop_uuid)
    dataflik = resolve_dataflik_id(rec)
    out = {
        "dataflik_id":      dataflik,
        "current_status":   rec.get("status"),
        "investor_score":   None,
        "on_market_score":  None,
        "realtor_score":    None,
        "distressors":      [],
        "lists":            rec.get("lists") or [],
        "tags":             rec.get("tags") or [],
        "error":            None,
    }
    if not dataflik:
        out["error"] = "no_dataflik_id_and_autocomplete_failed"
        return out
    try:
        detail = sm.get_detail(dataflik)
    except Exception as e:
        out["error"] = f"siftmap_detail_error: {type(e).__name__}: {str(e)[:120]}"
        return out

    inv = detail.get("investor_off_market_score")
    onm = detail.get("investor_on_market_score")
    rlt = detail.get("realtor_score")
    out["investor_score"]  = inv
    out["on_market_score"] = onm
    out["realtor_score"]   = rlt
    out["distressors"]     = active_distressors(detail.get("distressor_data"))

    if write_back and (inv is not None or onm is not None or rlt is not None):
        try:
            crm.update_ai_scores(
                prop_uuid,
                investor_score=inv,
                on_market_score=onm,
                realtor_score=rlt,
                dry_run=False,
            )
            out["wrote_to_crm"] = True
        except Exception as e:
            out["wrote_to_crm"] = False
            out["error"] = f"crm_patch_error: {type(e).__name__}: {str(e)[:120]}"
    return out


def main() -> int:
    write_back = "--no-write" not in sys.argv

    # Load inputs
    with open(AUDIT_CSV) as f:
        rows = list(csv.DictReader(f))
    prev_temp = json.loads(PREV_TEMP_FILE.read_text()) if PREV_TEMP_FILE.exists() else {}
    cache = load_cache()

    todo = [r for r in rows if r["record_uuid"] not in cache]
    print(f"Total Needs Review: {len(rows)}.  Already enriched: {len(cache)}.  TODO: {len(todo)}")
    if write_back:
        print("Mode: WRITE AI scores back to CRM")
    else:
        print("Mode: read-only (no CRM writes)")

    if todo:
        done = 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(enrich_one, r["record_uuid"], write_back): r for r in todo}
            for fut in as_completed(futures):
                r = futures[fut]
                try:
                    cache[r["record_uuid"]] = fut.result()
                except Exception as e:
                    cache[r["record_uuid"]] = {"error": f"top: {e}"}
                done += 1
                if done % 10 == 0:
                    save_cache(cache)
                    print(f"  …{done}/{len(todo)} done", flush=True)
        save_cache(cache)
        print(f"Enriched {done} records this run.")

    # Build the analysis CSV
    fields = [
        "record_uuid", "address", "city", "current_status", "current_phase",
        "prior_temperature",
        "investor_score", "on_market_score", "realtor_score",
        "distressors", "lists", "tags", "dataflik_id", "error",
    ]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            uuid = r["record_uuid"]
            e = cache.get(uuid, {})
            w.writerow({
                "record_uuid":       uuid,
                "address":           r["address"],
                "city":              r["city"],
                "current_status":    e.get("current_status") or r["current_status"],
                "current_phase":     r["current_phase"],
                "prior_temperature": prev_temp.get(uuid),
                "investor_score":    e.get("investor_score"),
                "on_market_score":   e.get("on_market_score"),
                "realtor_score":     e.get("realtor_score"),
                "distressors":       "; ".join(e.get("distressors", [])),
                "lists":             "; ".join(e.get("lists", [])),
                "tags":              "; ".join(e.get("tags", [])),
                "dataflik_id":       e.get("dataflik_id"),
                "error":             e.get("error"),
            })
    print(f"\nAnalysis CSV: {OUT_CSV}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
