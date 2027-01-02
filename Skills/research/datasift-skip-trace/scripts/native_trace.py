"""DataSift native skip trace. One exact Records preset per preview, no general API tool."""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import time

if __name__ == "__main__":
    sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "clients").is_dir()) / "clients"))

import datasift_account as ds
import trace_preset
from throttle import account_id
from trace_tags import TraceAccount, _tags, _uuid, apply_verified

PATH = ds.API + "/property/skip-trace/"
STOP = {"do not market", "recently sold", "reisift skipped", "datasift skipped", "deep dived",
        "smartskip skipped", "directskip skipped", "trestleiq scored"}


def _verify(account, uid):
    row = account._get(f"{ds.API}/property/{uid}/")
    if _uuid(row.get("uuid")) != uid or "status" not in row or row["status"] not in (None, ""):
        raise ds.CRMError("Record changed or status is not verified blank. Review the entire preset.")
    owner = row.get("owner")
    if not isinstance(owner, dict) or owner.get("skiptraced") is not False:
        raise ds.CRMError("Existing or uncertain trace history. Reconcile first.")
    if (row.get("secondary_owners") or row.get("has_pending_owner_update") or _tags(row) & STOP
            or any(owner.get(k) for k in ("dnc", "opt_out", "skiptrace_attempts"))):
        raise ds.CRMError("Suppression or past enrichment found. Review before continuing.")
    return _uuid(owner.get("uuid"))


def _price(raw):
    try:
        price = Decimal(str(raw))
    except InvalidOperation:
        return None
    if not price.is_finite() or price < 0:
        return None
    return str(price)


def _pricing(api, dry):
    """Check this connection each time. Distinguish a provider quote from an entitlement estimate."""
    quoted = _price(dry.get("cost"))
    try:
        addons = ds._rows(api._get(ds.API + "/addon/"))
        entries = [a for a in addons if isinstance(a, dict) and a.get("type") == "unlimited_skiptracing"]
    except (ds.CRMError, ds.DataSiftAuthError, OSError):
        entries = []
    unlimited = None
    if len(entries) == 1:
        item = entries[0]
        if item.get("active") is True and (item.get("subscribed") is True or item.get("included_in_plan") is True):
            unlimited = True
        elif item.get("active") is False:
            unlimited = False
    estimate = quoted
    if "cost" not in dry and dry.get("dry_run") is True and unlimited is True:
        estimate = "0"
    return {"cost": quoted, "unlimited_active": unlimited, "estimated_cost": estimate}


def run(preset, *, limit=1, pilot_property=None, exact_ids=None, accept_included=False,
        commit=False, confirm="", account=None):
    """Only the Operator's reserved write path can submit. The CLI only previews."""
    if not isinstance(preset, str) or not preset.strip() or type(limit) is not int or not 1 <= limit <= 250:
        raise ValueError("Specify a Records preset and a maximum of 1 to 250 properties.")
    if type(commit) is not bool:
        raise ValueError("commit must be a boolean.")
    api = account or ds.Account()
    if type(accept_included) is not bool:
        raise ValueError("Explicit boolean required for included tracing.")
    saved, must, members = trace_preset.selection(api, preset, limit, pilot_property, exact_ids=exact_ids)
    uid = saved["uuid"]
    owners = [_verify(api, record) for record in members]
    query = {"query": {"must": must}}
    probe = {**query, "dry_run": True}
    narrowed = pilot_property is not None or exact_ids is not None
    if narrowed:
        probe["expected_count"] = len(members)
    dry = api._call("POST", PATH, body=probe)
    count = dry.get("count") if isinstance(dry, dict) else None
    if type(count) is not int or count != len(members) or dry.get("number_of_records", count) != count:
        raise ds.CRMError("Skip-trace count differs from Records. Nothing submitted.")
    if trace_preset.members(api, must, limit) != members:
        raise ds.CRMError("Records changed during preview. Start over.")
    price = _pricing(api, dry)
    cost = price["cost"]
    eligible = count == 1 and cost is not None and Decimal(cost) == 0
    if accept_included and narrowed and price["unlimited_active"] and price["estimated_cost"] == "0":
        account_settings = api.me()
        active = [r for r in ds._rows(api._get(ds.API + "/addon/")) if r.get("type") == "unlimited_skiptracing"]
        price["covered"] = bool(len(active) == 1 and all(active[0].get(k) is True for k in
                                ("active", "included_in_plan", "subscribed"))
                                and "free-skiptracing" in (account_settings.get("feature_flags") or [])
                                and "unlimited_skiptracing" in (account_settings.get("addons") or []))
        eligible = eligible or (price["covered"] and dry.get("dry_run") is True and "cost" not in dry)
    body = {**query, "expected_count": count}
    scope = {"account": account_id(), "preset": uid, "title": saved["title"], "ids": members, "owners": owners}
    context = {"records": count, "price": price, "acts_on": scope}
    plan = api._write("POST", PATH, body, commit=False, **context)
    digest = ds.plan_digest(plan)
    if not commit:
        return {**plan, "confirm_code": digest[:6], "state": "preview", "preset": saved["title"],
                "next": ("Unlimited active. Expected zero incremental cost, no provider quote. No activity started."
                         if cost is None and price["estimated_cost"] == "0" else
                         "Verify the selection and charge. Missing pricing is unknown. No activity started."),
                "pilot_eligible": eligible}
    if not scope["account"] or account_id() != scope["account"]:
        raise ds.CRMError("Verify the account before submitting.")
    if not eligible:
        raise ds.CRMError("Need a quoted free pilot or explicit acceptance of verified included tracing.")
    if not confirm or confirm != digest[:6] or digest not in (ds._APPROVED_PLANS.get() or ()):
        raise ds.CRMError("A fresh, matching approval and confirmation code are required.")
    started = time()
    receipt = api._write("POST", PATH, body, commit=True, **context).get("result")
    # Never claim completion, including on HTTP 200. A lost reply must not auto-submit again.
    if not isinstance(receipt, dict) or receipt.get("success") is False or receipt.get("error"):
        return {"commit": True, "state": "reconcile", "complete": False}
    activity = receipt.get("activity_id") or receipt.get("uuid")
    if not isinstance(activity, str) or not ds.UUID.fullmatch(activity):
        if (type(receipt.get("number_of_records")) is int and receipt["number_of_records"] == count
                and "cost" in receipt and "cost_per_owner" in receipt):
            return {"commit": True, "state": "pending", "complete": False, "records": count,
                    "monitor": {**scope, "started": started}}
        return {"commit": True, "state": "reconcile", "complete": False}
    if count > 1:
        return {"commit": True, "state": "pending", "complete": False, "records": count,
                "activity_id": activity, "batch_scope": scope}
    return {"commit": True, "state": "pending", "complete": False, "records": count,
            "activity_id": activity, "trace_scope": {"account": scope["account"], "provider": "DataSift",
                                                      "property": members[0],
                                                      "owner": owners[0], "activity": activity}}


def inspect_record(uid, *, account=None):
    """Reconcile only a recorded member. Never expose phones or mistake an old tag for completion."""
    api = account or ds.Account()
    uid = _uuid(uid)
    row = api._get(f"{ds.API}/property/{uid}/")
    if _uuid(row.get("uuid")) != uid:
        raise ds.CRMError("Wrong record returned.")
    owner = row.get("owner") or {}
    phones = owner.get("phones")
    return {"skiptraced": owner.get("skiptraced"), "has_phones": row.get("has_phones", owner.get("has_phones")),
            "number_count": len(phones) if isinstance(phones, list) else None,
            "tag_present": bool(_tags(row) & {"reisift skipped", "datasift skipped"}),
            "next": "Match to the completed activity before advancing."}


def _completed(api, activity):
    # Default feed is uploads. Match by ID, never by latest timestamp or a shrinking preset.
    feed = api._get(f"{ds.API}/activity/", {"type": "skip_trace", "ordering": "-created", "limit": 100})
    matches = [r for r in feed.get("results", []) if r.get("uuid") == activity and r.get("type") == "skip_trace"]
    if len(matches) != 1:
        return "reconcile"
    job = matches[0]
    status = str(job.get("status")).lower()
    if status in {"pending", "queued", "processing", "in_progress", "running"}:
        return "pending"
    if status in {"complete", "completed"} and job.get("total") == job.get("processed") == 1:
        return "completed"
    return "reconcile"


def tag_results(receipt, verified, *, commit=False, account=None, csv_stream=None):
    """Private worker only. verified is a matched provider result, never model arguments or a whole owner list.

    CSV mode writes to a private file supplied by the operator. It cannot change the CRM.
    """
    if type(commit) is not bool or (commit and csv_stream is not None):
        raise ValueError("Use a private export or an approved API write, never both.")
    api = account or TraceAccount()
    scope = receipt.get("trace_scope")
    if (not isinstance(scope, dict) or receipt.get("state") != "pending" or not account_id()
            or scope.get("account") != account_id()
            or not receipt.get("activity_id") or scope.get("activity") != receipt["activity_id"]):
        return {"state": "reconcile", "complete": False}
    for key in ("property", "owner", "activity"):
        _uuid(scope.get(key))
    state = _completed(api, scope["activity"])
    if state != "completed":
        return {"state": state, "complete": False}
    return apply_verified("DataSift", scope, verified, account=api, commit=commit, csv_stream=csv_stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Preview only. Never launches an activity.")
    parser.add_argument("preset")
    parser.add_argument("--limit", type=int, default=1)
    args = parser.parse_args()
    preview = run(args.preset, limit=args.limit)
    print(json.dumps({k: preview[k] for k in ("state", "preset", "records", "price", "pilot_eligible")}))
