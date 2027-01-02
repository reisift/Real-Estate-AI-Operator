"""DirectSkip. Resolve one owner at a time. Hold multi-match responses for a person."""
from uuid import uuid4

import datasift_account as ds
import trace_preset
import trace_tags
import trace_family
from throttle import account_id
import directskip


def run(preset, *, limit=1, pilot_property=None, unit_cents=None, run_id=None, approved_plan=None, claim_once=None,
        account=None, transport=None, save_result=None):
    """DirectSkip v2 handles one search per POST. Checkpoint each response before sending the next."""
    plan, items = trace_preset.external_plan(account or ds.Account(), "DirectSkip", directskip.prepare,
                                             preset, limit, unit_cents, run_id or uuid4(), pilot_property)
    if approved_plan is None:
        return plan
    if len(items) > 1 and not callable(save_result):
        raise ValueError("Multiple DirectSkip searches need a private result checkpoint.")
    trace_preset.authorize(plan, approved_plan, claim_once)
    results = []
    connection = trace_preset.connection("DirectSkip")
    for scope, request, expected in items:
        if account_id() != scope["account"] or connection != trace_preset.connection("DirectSkip"):
            raise ds.CRMError("Connection changed. Reconcile saved results.")
        result = submit(request, approved_request=expected, transport=transport)
        item = {"scope": scope, "result": result}
        if save_result is not None:
            save_result(item)
        results.append(item)
        if not result["complete"]:
            return {"state": "review", "items": results, "unsubmitted": len(items) - len(results)}
    return {"state": "results", "items": results}


def preview(row):
    return {"reference": directskip.prepare(row)["custom_field_1"], "searches": 1, "state": "preview"}


def submit(row, *, approved_request, transport=None):
    if directskip.prepare(row) != approved_request:
        raise ValueError("Reapprove the changed DirectSkip request.")
    data = directskip.search(row, transport=transport)
    return reconcile(approved_request["custom_field_1"], data)


def reconcile(reference, data):
    if not reference or (data.get("input") or {}).get("custom_field1") != reference:
        raise ValueError("DirectSkip subject mismatch.")
    contacts = data.get("contacts")
    code = data.get("result_code")
    if code == [] and contacts == [] and (data.get("status") or {}).get("error") == "":
        return {"state": "review", "reason": "empty_unconfirmed", "complete": False}
    if ((data.get("status") or {}).get("error") != "" or not isinstance(code, dict) or code.get("result_code") != "CI"
            or not isinstance(contacts, list) or len(contacts) != 1 or not isinstance(contacts[0], dict)
            or not contacts[0].get("names")):
        return {"state": "review", "complete": False}
    contact = contacts[0]
    if not isinstance(contact.get("phones", []), list) or not isinstance(contact.get("relatives", []), list):
        return {"state": "review", "complete": False}
    return {"state": "match", "complete": True, "provider": "DirectSkip",
            "reference": reference, "names": contact["names"],
            "subject_addresses": contact.get("confirmed_address") or [],
            "phones": contact.get("phones") or [],
            "relatives": [{"name": r.get("name"), "phones": r.get("phones") or []}
                          for r in contact.get("relatives") or []]}


def tag_results(scope, result, verified, *, commit=False, account=None, csv_stream=None):
    """Use a private job and independently reviewed selection. New numbers require explicit approval."""
    return trace_tags.external("DirectSkip", scope, result, verified, commit=commit,
                               account=account, csv_stream=csv_stream)


def finish_record(item, day, **options):
    """Private standalone note + source and family tags. Preview first, then commit after approval."""
    if item["scope"]["provider"] != "DirectSkip":
        raise ValueError("Expected a DirectSkip receipt.")
    return trace_family.finish([item], day, **options)
