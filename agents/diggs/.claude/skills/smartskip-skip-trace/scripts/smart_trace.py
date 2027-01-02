"""Prepare an owner search and reconcile SmartSkip responses in a private worker."""
from uuid import uuid4

import datasift_account as ds
import trace_preset
import trace_tags
import trace_family
from throttle import account_id
from smartskip import SmartSkip, prepare


def run(preset, *, limit=1, pilot_property=None, unit_cents=None, run_id=None, approved_plan=None, claim_once=None,
        account=None, client=None):
    """Resolve an independent Records preset. Re-enter with the same run ID after exact approval."""
    plan, items = trace_preset.external_plan(account or ds.Account(), "SmartSkip", prepare, preset, limit,
                                             unit_cents, run_id or uuid4(), pilot_property)
    if approved_plan is None:
        return plan
    client = client or SmartSkip()
    trace_preset.authorize(plan, approved_plan, claim_once)
    rows = [item[1] for item in items]
    if len(rows) == 1:
        receipt = client.submit(rows[0], idempotency_key=approved_plan)
    else:
        receipt = client.submit_batch(rows, idempotency_key=approved_plan)
    return {"state": "pending", "receipt": receipt, "scopes": [item[0] for item in items],
            "connection": trace_preset.connection("SmartSkip")}


def check_run(job, *, client=None):
    """One polling pass. Never submit from this function. Keep the return value private."""
    client = client or SmartSkip()
    scopes = job["scopes"]
    receipt = job["receipt"]
    if (not scopes or not job.get("connection") or job["connection"] != trace_preset.connection("SmartSkip")
            or any(s["account"] != account_id() or s["provider"] != "SmartSkip" for s in scopes)):
        raise ds.CRMError("Connection or provider changed.")
    if len(scopes) == 1:
        detail = client.search(receipt["id"])
        if detail["status"] in ("queued", "running"):
            return {"state": "pending"}
        accepted, rows = [receipt], [detail]
    else:
        page = client.batch(receipt)
        if page["status"] != "completed":
            return {"state": "pending"}
        accepted, rows = receipt["records"], page["records"]
    results = []
    for scope, ref, row in zip(scopes, accepted, rows, strict=True):
        if scope["activity"] != ref["client_reference"]:
            raise ValueError("SmartSkip receipt does not match the saved subject.")
        results.append({"scope": scope, "result": reconcile(ref, row)})
    return {"state": "results", "items": results}


def preview(row):
    data = prepare(row)
    return {"reference": data["client_reference"], "searches": 1, "state": "preview"}


def submit(client, row, *, approved_request, key):
    # approved_request is the immutable request from the trusted job, never a model argument.
    if not key or prepare(row) != approved_request:
        raise ValueError("Reapprove the changed SmartSkip request.")
    return client.submit(row, idempotency_key=key)


def reconcile(receipt, result):
    if (not receipt.get("id") or not receipt.get("client_reference") or
            any(result.get(k) != receipt[k] for k in ("id", "client_reference"))):
        raise ValueError("Search result does not match its receipt.")
    status = result.get("status")
    if status in ("queued", "running", "failed"):
        return {"state": status, "complete": False}
    if status != "completed" or result.get("results_deleted") is not False:
        return {"state": "review", "complete": False}
    summary = result.get("result")
    if summary is not None and not isinstance(summary, dict):
        return {"state": "review", "complete": False}
    if result.get("outcome") == "no_match":
        if "result" in result and not summary:
            return {"state": "review", "complete": False}
        if result.get("results") or (summary and (summary.get("results") or summary.get("record_count") != 0)):
            return {"state": "review", "complete": False}
        return {"state": "no_match", "complete": True, "provider": "SmartSkip",
                "reference": receipt["client_reference"], "people": [], "excluded": []}
    hits = result.get("results") if "results" in result else (result.get("result") or {}).get("results")
    if result.get("outcome") != "match" or not isinstance(hits, list) or len(hits) != 1:
        return {"state": "review", "complete": False}
    if summary is not None and summary.get("record_count") != 1:
        return {"state": "review", "complete": False}
    hit = hits[0]
    if not isinstance(hit, dict) or not hit.get("name") or not isinstance(hit.get("phones"), list):
        return {"state": "review", "complete": False}
    if hit.get("phone_count", len(hit["phones"])) != len(hit["phones"]):
        return {"state": "review", "complete": False}
    people = [{"name": hit["name"], "relationship": "subject", "phones": hit["phones"]}]
    for relative in hit.get("relatives") or []:
        if (not isinstance(relative, dict) or not relative.get("name")
                or not isinstance(relative.get("phones", []), list)
                or (relative.get("address") is not None and not isinstance(relative["address"], dict))):
            return {"state": "review", "complete": False}
        # Preserve address components and observation dates. This is not verified mailing data.
        people.append({k: relative.get(k) for k in ("name", "relationship", "phones", "address")})
    return {"state": "match", "complete": True, "provider": "SmartSkip",
            "reference": receipt["client_reference"], "people": people,
            "excluded": [a.get("name") for a in hit.get("associates") or []]}


def tag_results(scope, result, verified, *, commit=False, account=None, csv_stream=None):
    """Use a private job and independently reviewed selection. New numbers require explicit approval."""
    return trace_tags.external("SmartSkip", scope, result, verified, commit=commit,
                               account=account, csv_stream=csv_stream)


def finish_record(item, day, **options):
    """Private standalone note + source and family tags. Preview first, then commit after approval."""
    if item["scope"]["provider"] != "SmartSkip":
        raise ValueError("Expected a SmartSkip receipt.")
    return trace_family.finish([item], day, **options)
