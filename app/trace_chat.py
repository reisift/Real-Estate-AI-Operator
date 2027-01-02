"""Operator-only, one-property tracing. Private receipts stay out of model/tool output."""
from __future__ import annotations

import copy
import dataclasses
import os
import re
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal

from . import state

NATIVE = "datasift-skip-trace"
SMART = "smartskip-skip-trace"
DIRECT = "directskip-skip-trace"
SCORE = "trestleiq-number-score"
SKILLS = {NATIVE: "native_trace", SMART: "smart_trace", DIRECT: "direct_trace", SCORE: "number_score"}
PREFIX = "private-trace:"
_CONTEXT = ContextVar("skip_operator", default=None)


def _operator(payload):
    actor = str(payload.get("operator_id") or "")
    room = str(payload.get("conversation_id") or payload.get("channel_id") or "")
    allowed = {s.strip() for s in os.getenv("SKIP_TRACE_OPERATORS", "").split(",") if s.strip()}
    if not actor or not room or actor not in allowed or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id", "read_only",
        "status_only", "voice", "scheduled", "no_lookups",
    )):
        return None
    return [actor, room, str(payload.get("platform") or ""), str(payload.get("thread") or "")]


def bind(tools, payload):
    def wrap(tool):
        def run(args):
            token = _CONTEXT.set(_operator(payload))
            try:
                return tool.run(args)
            finally:
                _CONTEXT.reset(token)
        return dataclasses.replace(tool, run=run)
    return [wrap(tool) if tool.skill in SKILLS else tool for tool in tools]


def _script(agent, skill, script=None):
    from . import skills
    return skills._load_module(agent.skills_dir / skill / "scripts" / ((script or SKILLS[skill]) + ".py"))


def _connection(skill):
    import trace_preset as tp
    key = {SMART: "SMARTSKIP_KEY", DIRECT: "DIRECTSKIP_API_KEY", SCORE: "TRESTLE_API_KEY"}.get(skill)
    if not key:
        return "included"
    secret = os.getenv(key, "").strip()
    return tp._digest([key, secret, str(_rate(skill))]) if secret else ""


def _rate(skill):
    key = {SMART: "SMARTSKIP_USD_PER_SEARCH", DIRECT: "DIRECTSKIP_USD_PER_SEARCH",
           SCORE: "TRESTLE_USD_PER_PHONE"}[skill]
    value = os.getenv(key, "").strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,5})?", value) and Decimal(value) > 0:
        return Decimal(value)
    return None


def _error(why):
    return {"ok": False, "error": why}


def _store(key, old, new):
    def compare(value):
        if value != old:
            return value, False
        return new, True
    if not state.update(key, compare):
        raise ValueError("Trace changed.")


def _check(agent, job):
    from throttle import account_id
    from .skills import revision
    allowed = {s.strip() for s in os.getenv("SKIP_TRACE_OPERATORS", "").split(",")}
    return (agent.assigned("datasift-account") and agent.may_write("datasift-account")
            and job["account"] == account_id() and job["agent"] == agent.name and job["actor"] in allowed
            and all(agent.assigned(k) and agent.may_write(k) and revision(agent, k) == v
                    and _connection(k) == job["connections"][k] for k, v in job["revisions"].items()))


def _summary(job):
    if job.get("counts"):
        return {**job["counts"], "state": job["state"]}
    return {"state": job["state"], "reference": job["property"][:8], "steps": job["steps"],
            "scored": sum(r["complete"] for r in job.get("scores", {}).values()),
            "searches_ready": len(job["items"]), "native_labels_saved": bool(job.get("native_saved")),
            "native_phones": len(job.get("native", {}).get("numbers", [])),
            "held": len(job.get("held", [])), "omitted": job.get("omitted", 0)}


def _preview(question, material):
    import datasift_account as ds
    import trace_preset as tp
    # Hash the private diff. The ordinary approval path only sees this envelope, never phone data.
    packet = {"method": "TRACE", "path": "private/one", "risk": "confirm",
              "body": {"digest": "_".join(re.findall("....", tp._digest([question, material])))}, "trace_ask": question, "commit": False}
    return {**packet, "confirm_code": ds.plan_digest(packet)[:6]}


def invoke(agent, skill, args):
    try:
        return _invoke(agent, skill, args)
    except Exception as exc:
        return _error(f"Trace paused ({type(exc).__name__}). Check status and reconcile before retrying.")


def _invoke(agent, skill, args):
    from throttle import account_id
    import datasift_account as ds
    import trace_preset as tp
    from trace_tags import TraceAccount, _tags, _number, _uuid
    from .skills import revision
    who = _CONTEXT.get()
    if not who or not account_id():
        return _error("Set SKIP_TRACE_OPERATORS for the authorized text user and connect DataSift.")
    action = args.get("action")
    preset = args.get("preset")
    prop = args.get("property_id") or None
    commit = args.get("commit", False)
    if (not isinstance(preset, str) or not preset.strip() or type(commit) is not bool
            or action not in ("run", "status", "save") or (args.get("confirm") and not commit)
            or set(args) - {"action", "preset", "property_id", "commit", "confirm"}):
        return _error("Use the same Records preset and one property for each step.")
    if prop:
        prop = _uuid(prop)
    key = PREFIX + tp._digest([account_id(), who, agent.name, preset.strip(), prop])
    previous = state.get(key)
    if previous and not _check(agent, previous):
        return _error("Access or assignment changed. Reconcile the earlier job.")
    if action == "status":
        return _summary(previous) if previous else {"state": "no job in this conversation"}
    if not agent.assigned(skill) or not agent.may_write(skill) or not agent.assigned("datasift-account") or not agent.may_write("datasift-account"):
        return _error("Tracing requires an enabled write assignment and Records access.")
    if previous and previous["state"] != "ready":
        return _summary(previous)
    if not previous and action != "run":
        return _error("No completed trace here. Start with a run preview.")
    api = TraceAccount()
    if previous:
        job = copy.deepcopy(previous)
        target = job["property"]
    else:
        try:
            saved, _, ids = tp.selection(api, preset, 1, prop)
        except ds.CRMError:
            return _error("Use one eligible property in an exact list-scoped preset, or add its property UUID.")
        target, = ids
        job = dict(account=account_id(), agent=agent.name, actor=who[0], property=target, steps=[],
                   state="ready", items=[], connections={}, revisions={}, preset_id=saved["uuid"],
                   day=datetime.now(timezone.utc).date().isoformat(), started=int(time.time()))
    row, owner, oid = _row(api, target)
    if job.setdefault("owner", oid) != oid or job.setdefault("identity", tp._digest(
            [owner.get("first_name"), owner.get("last_name"), owner.get("address"), row.get("address")])) != tp._digest(
            [owner.get("first_name"), owner.get("last_name"), owner.get("address"), row.get("address")]):
        return _error("Owner or address changed. Reconcile first.")
    if not _connection(skill):
        return _error("Missing the provider key. Follow the skip-trace setup guide.")
    mod = _script(agent, skill)
    job["revisions"][skill] = revision(agent, skill)
    job["connections"][skill] = _connection(skill)
    label = f"{saved_title(api, job)} · property {target[:8]}"
    items = job["items"]
    if action == "save":
        return _save(agent, skill, mod, args, api, key, previous, job, label, row)
    if skill in job["steps"] or SCORE in job["steps"]:
        return _summary(job)
    if NATIVE in job["steps"] and not job.get("native_saved"):
        return _error("Verify and save native labels before the next provider.")
    if skill == NATIVE and previous:
        return _error("Native tracing must come first.")
    if skill == NATIVE:
        params = dict(preset=job["preset_id"], exact_ids=[target], accept_included=True, account=api)
        plan = mod.run(**params)
        if not plan["pilot_eligible"]:
            return _error("No verified included or explicitly free trace. Check account pricing.")
        ask = f"Trace {label} with DataSift and update the owner? Expected $0 under verified coverage."
        material = ds.plan_digest(plan)
    elif skill in (SMART, DIRECT):
        name = "SmartSkip" if skill == SMART else "DirectSkip"
        if name.lower()+" skipped" in _tags(row):
            return _error("This provider already traced this record. Check its history.")
        ref = tp._digest([key, target, oid, name])[:32]
        request = tp._request(name, row, owner, ref)
        expected = mod.prepare(request) if skill == SMART else mod.directskip.prepare(request)
        rate = _rate(skill)
        if not rate:
            return _error("Set this provider's verified per-search USD rate first.")
        material = [expected, str(rate)]
        ask = f"Send the owner name and {'property address' if skill == SMART else 'property and mailing addresses'} for {label} to {name} for one search at the configured ${rate} rate?"
    else:
        import trace_family
        phones = {_number(p["number"]) for p in owner["phones"]}
        held = {_number(p["number"]) for p in owner["phones"] if p.get("dnc") or p.get("opt_out")
                or p.get("status") not in ("UNKNOWN", None, "")}
        if items:
            family = trace_family.assemble(items, row, job["day"], candidates_only=True)
            phones.update(family["phone_tags"])
            held.update(family["held"])
        prior = {}
        for phone in owner["phones"]:
            known = [t for t in trace_family.TIERS if t.lower() in _tags(phone)]
            if len(known) > 1:
                return _error("Resolve conflicting existing dial tiers before scoring.")
            if known:
                prior[_number(phone["number"])] = known[0]
        job["prior"] = prior
        numbers = sorted(phones - held - prior.keys())
        rate = _rate(skill)
        if not rate or not numbers:
            return _error("Check the phone rate and eligible numbers. No scoring ordered.")
        job["held"] = sorted(held)
        material = [numbers, str(rate), tp._digest(owner["phones"])]
        ask = f"Send {len(numbers)} unique phones for {label} to TrestleIQ for scoring at ${rate} each (estimated ${rate*len(numbers)})?"
    packet = _authorize(args, ask, [key, previous, job["connections"], job["identity"], material])
    if packet:
        return packet
    job["steps"].append(skill)
    job["state"] = "reconcile"
    job["last"] = time.time()
    _store(key, previous, job)
    claimed = copy.deepcopy(job)
    claim = [job["account"], target, oid, skill]
    if skill == SCORE:
        claim.append(numbers)
    if not _check(agent, job) or not state.claim_once("trace-order:"+tp._digest(claim)):
        return _error("Prior order or changed access. Reconcile before retrying.")
    if skill == NATIVE:
        with ds.Account.approved_plans([material]):
            receipt = mod.run(**params, commit=True, confirm=plan["confirm_code"])
        if receipt["state"] == "pending":
            job["monitor"] = receipt.get("monitor") or dict(account=job["account"], ids=[target],
                owners=[oid], started=job["last"], activity_id=receipt["activity_id"])
            job["state"] = "pending"
    elif skill in (SMART, DIRECT):
        scope = dict(account=job["account"], property=target, owner=oid, activity=ref, subjects=1, provider=name)
        if skill == SMART:
            receipt = mod.submit(mod.SmartSkip(), request, approved_request=expected, key=ref)
            job["smart"] = dict(scopes=[scope], receipt=receipt, connection=tp.connection(name))
            job["state"] = "pending"
        else:
            result = mod.submit(request, approved_request=expected)
            if result["complete"]:
                items.append(dict(scope=scope, result=result))
                job["state"] = "ready"
    else:
        job.update(state="pending", numbers=numbers, scores={}, inventory=tp._digest(owner["phones"]))
    job["next"] = time.time()+5
    _store(key, claimed, job)
    return _summary(job)


def _authorize(args, ask, material):
    import datasift_account as ds
    packet = _preview(ask, material)
    if not args.get("commit"):
        return packet
    if (ds._READ_ONLY.get() or args.get("confirm") != packet["confirm_code"]
            or ds.plan_digest(packet) not in (ds._APPROVED_PLANS.get() or ())):
        return _error("A matching delivered preview and operator confirmation code are required.")
    return None


def _row(api, target):
    import datasift_account as ds
    from trace_tags import _tags, _uuid
    row = api._get(ds.API+"/property/"+target+"/")
    owner = row["owner"]
    if (row["uuid"] != target or row.get("secondary_owners") or row.get("has_pending_owner_update")
            or owner.get("dnc") or owner.get("opt_out") or row["status"] not in (None, "")
            or _tags(row) & {"do not market", "recently sold", "deep dived"}
            or owner.get("total_phones") != len(owner["phones"])):
        raise ds.CRMError("Reconcile record.")
    return row, owner, _uuid(owner["uuid"])


def saved_title(api, job):
    name = api.filter_preset(job["preset_id"])["title"]
    if not re.fullmatch(r"[\w .()&/|_+–-]{1,120}", name):
        raise ValueError("Unclear preset name.")
    return name


def _save(agent, skill, mod, args, api, key, previous, job, label, row):
    import datasift_account as ds
    import trace_family
    import trace_preset as tp
    from trace_tags import _number, _tags
    if skill not in job["steps"]:
        return _error("That step has no completed result in this conversation.")
    if skill == NATIVE:
        if job.get("native_saved"):
            return _summary(job)
        verified = job["native"]
        scope = verified["trace_scope"]
        receipt = dict(trace_scope=scope, state="pending", activity_id=scope["activity"])

        def apply(commit):
            return mod.tag_results(receipt, verified, account=api, commit=commit)

        plan = apply(False)
        if plan["state"] not in ("preview", "verified"):
            return _error("Native activity needs reconciliation.")
        ask = f"Apply the DataSift source to {len(verified['numbers'])} phones and mark {label} traced?"
    elif job["items"]:
        if skill != job["steps"][-1]:
            return _error("Use the last completed provider to preview the combined save.")

        def apply(commit):
            return trace_family.finish(job["items"], job["day"], scores=job.get("scores"),
                                       held=job.get("held", ()), account=api, commit=commit,
                                       claim_once=state.claim_once)

        plan = apply(False)
        if plan["omitted"] and not job.get("scores"):
            return _error("Score all candidates before adding phones at the 30-phone limit.")
        job["omitted"] = len(plan["omitted"])
        job["held"] = sorted(set(job.get("held", [])) | set(plan["held"]))
        sources = " + ".join(plan["sources"])
        ask = (f"Save {sources} on {label}, including {len(plan['phone_tags'])} phones with source and applicable "
               f"relationship and dial tags, provider completion tags and one private note with the subject and "
               f"{plan['people']} relatives (names, phone endings and available addresses)? "
               f"{len(plan['held'])} held from dialing, {job['omitted']} omitted. No removals.")
    else:
        if skill != SCORE:
            return _error("No result ready to save.")
        plan = {"plan_ids": []}

        def apply(commit):
            return {"state": "verified"}

        ask = f"Save verified dial tags for {len(job['scores'])} numbers on {label}?"
    extra = []
    if skill == SCORE:
        import trace_family
        scores = job["scores"]
        current = {_number(p["number"]): p for p in row["owner"]["phones"]}
        wanted = set(current) | set(plan.get("phone_tags", {}))
        if tp._digest(row["owner"]["phones"]) != job["inventory"]:
            return _error("Phones changed after scoring. Reconcile before saving.")
        prior_tags = job.get("prior", {})
        verified_tags = mod.tag_preview(wanted - prior_tags.keys(), scores, held=job.get("held", ()))
        verified_tags["phone_tags"].update(prior_tags)
        path = ds.API + "/property/" + job["property"] + "/"
        append = []
        for num, tier in verified_tags["phone_tags"].items():
            if num not in current:
                continue
            tags = _tags(current[num])
            prior = {t.lower() for t in trace_family.TIERS} & tags
            if prior and prior != {tier.lower()}:
                return _error("Review a differing prior dial tier before saving.")
            if not prior and num not in plan.get("phone_tags", {}):
                append.append({"number": num, "tags": [tier]})
        if append:
            extra.append((path+"add-phone-tag/", append))
        if verified_tags["property_tag"] and not job.get("held") and "trestleiq scored" not in _tags(row):
            extra.append((path+"add-tags/", {"tags": "TrestleIQ Scored"}))
            ask += " Includes TrestleIQ Scored."
    context = {"acts_on": {"run": key, "owner": job["owner"]}}
    extra_ids = [ds.plan_digest(api._write("POST", url, body, commit=False, **context)) for url, body in extra]
    digests = plan.get("plan_ids", []) + extra_ids
    packet = _authorize(args, ask, [key, previous, digests, job["revisions"], tp._digest(row["owner"]["phones"])])
    if packet:
        return packet
    job["state"] = "reconcile"
    _store(key, previous, job)
    claimed = copy.deepcopy(job)
    if not _check(agent, job):
        return _error("Access changed. Review the saved results.")
    with ds.Account.approved_plans(digests):
        if apply(True).get("state") != "verified":
            return _error("Write not verified. Check Records before retrying.")
        for url, body in extra:
            fresh, owner, oid = _row(api, job["property"])
            now = {_number(p["number"]): p for p in owner["phones"]}
            if oid != job["owner"] or set(now) != wanted or not _check(agent, job):
                return _error("Owner or phones changed. Reconcile before retrying.")
            if url.endswith("/add-tags/") and not all(
                    t.lower() in _tags(now[n]) for n, t in verified_tags["phone_tags"].items()):
                return _error("Verify all phone tags first.")
            api._write("POST", url, body, commit=True, **context)
            fresh, owner, oid = _row(api, job["property"])
            now = {_number(p["number"]): p for p in owner["phones"]}
            if oid != job["owner"] or (isinstance(body, dict) and "trestleiq scored" not in _tags(fresh)) or (
                    isinstance(body, list) and any(v["tags"][0].lower() not in _tags(now[v["number"]]) for v in body)):
                return _error("Unverified change. Reconcile before retrying.")
    if skill == NATIVE:
        job.update(native_saved=True, state="ready")
    else:
        job["state"] = "saved"
    summary = _summary(job)
    if skill != NATIVE:
        job = _compact(job)
    _store(key, claimed, job)
    return {**summary, "verified": True}


def _compact(job):
    return {k: v for k, v in job.items() if k not in ("monitor", "smart", "numbers", "native", "scores", "held", "prior")} | {
        "items": [], "compact": True, "counts": _summary(job)}


def tick():
    """Resume private receipts only. No new trace submission or record write from a timer."""
    from throttle import account_id
    from .registry import load_agents
    if not os.getenv("SKIP_TRACE_OPERATORS") or not account_id():
        return
    agents = None
    for key in state.keys(PREFIX):
        old = state.get(key)
        if not old or old.get("compact"):
            continue
        now = time.time()
        if now - old["started"] > 86400:
            _store(key, old, _compact({**old, "state": "timed_out"}))
            continue
        if old["state"] != "pending" or now < old.get("next", 0) or account_id() != old["account"]:
            continue
        if agents is None:
            agents = load_agents()
        agent = agents.get(old["agent"])
        if not agent or not _check(agent, old):
            continue
        locked = {**old, "next": now + 120}
        try:
            _store(key, old, locked)
        except ValueError:
            continue
        job = copy.deepcopy(old)
        try:
            _advance(key, job, agent, now)
        except Exception:
            job["state"] = "reconcile"
        _store(key, locked, job)


def _advance(key, job, agent, now):
    import datasift_account as ds
    import trace_preset as tp
    from trace_tags import _number
    last = job["steps"][-1]
    job["next"] = now + 5
    if last == NATIVE:
        result = _script(agent, last, "trace_monitor").poll_native(job["monitor"])
        if result["complete"]:
            job.update(native=result["items"][0], state="ready")
        elif result["state"] == "pending":
            job["next"] = result["next_check"]
        else:
            job["state"] = "reconcile"
    elif last == SMART:
        data = _script(agent, last).check_run(job["smart"])
        if data["state"] == "pending":
            job["next"] = now + (15 if now - job["last"] < 120 else 60 if now - job["last"] < 900 else 300)
            return
        item, = data["items"]
        if item["result"]["complete"]:
            job["items"].append(item)
            job["state"] = "ready"
        else:
            job["state"] = "reconcile"
    elif last == SCORE:
        pending = [n for n in job["numbers"] if n not in job["scores"]]
        if pending:
            row, owner, oid = _row(ds.Account(), job["property"])
            before = tp._digest([owner.get("first_name"), owner.get("last_name"), owner.get("address"), row.get("address")])
            current = tp._digest(owner["phones"])
            if oid != job["owner"] or before != job["identity"] or current != job["inventory"]:
                job["state"] = "reconcile"
                return
            n = _number(pending[0])
            if not state.claim_once("trace-score:"+tp._digest([job["account"], job["property"], oid, n])):
                job["state"] = "reconcile"
                return
            result = _script(agent, last).score_one(n, approved_number=n)
            job["scores"][n] = result
            if not result["complete"]:
                job["held"].append(n)
        if len(job["scores"]) == len(job["numbers"]):
            job["state"] = "ready"
        elif len(job["scores"]) < len(job["numbers"]):
            job["next"] = now + 5
