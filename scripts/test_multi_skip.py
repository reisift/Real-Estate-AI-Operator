"""Synthetic provider and skill tests. No accounts, writes, local .env, or model calls."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("datasift-skip-trace", "smartskip-skip-trace", "directskip-skip-trace", "trestleiq-number-score")
FOLDERS = [ROOT / "Skills" / "research" / name for name in NAMES]
sys.path[:0] = [str(ROOT), str(ROOT / "clients"), str(ROOT / "scripts"), *(str(p / "scripts") for p in FOLDERS)]

import datasift_account as ds  # noqa: E402
import direct_trace  # noqa: E402
import directskip  # noqa: E402
import native_trace  # noqa: E402
import number_score  # noqa: E402
import smart_trace  # noqa: E402
import smartskip  # noqa: E402
from skip_provider import ProviderError  # noqa: E402


def uid(n):
    return str(UUID(int=n))


class Account(ds.Account):
    def __init__(self):
        super().__init__()
        self.saved = {"uuid": uid(200), "title": "Pilot", "type": "properties",
                      "filters": {"must": {"all_lists": [uid(300)]}}}
        self.rows = [uid(1)]
        self.detail = {"status": None, "tags": [], "owner": {"uuid": uid(2), "skiptraced": False}}
        self.dry = {"count": 1, "cost": "0.00"}
        self.sent = []
        self.after = None
        self.whole = 999

    def resolve(self, kind, name, *, exact=False):
        if kind == "list":
            return super().resolve(kind, name, exact=exact)
        assert exact and kind == "filter preset" and name == "Pilot"
        return self.saved["uuid"]

    def filter_preset(self, preset):
        return self.saved

    def _compile(self, must):
        return must

    def total_records(self):
        return self.whole

    def _search(self, must, *, limit=1, offset=0):
        return len(self.rows), [{"uuid": u} for u in self.rows[offset:offset+limit]]

    def _get(self, path):
        return {"uuid": path.split("/")[-2], **self.detail}

    def _call(self, method, path, *, body=None, **kwargs):
        assert method == "POST" and path == native_trace.PATH
        if body.get("dry_run") is True:
            if self.after:
                self.rows = self.after
            return self.dry
        self.sent.append(body)
        return {"success": True, "uuid": uid(500)}


class Plan(unittest.TestCase):
    def test_default_owner_and_order(self):
        from plan_multi_skip import BOOK, plan, recipe
        from types import SimpleNamespace

        stages = recipe(ROOT / "playbooks" / (BOOK + ".md"))
        self.assertEqual(stages, list(NAMES))
        agent = SimpleNamespace(name="researcher", playbooks=[BOOK], installed_skills=lambda: [NAMES[0], NAMES[-1]],
                                assigned=lambda name: name == NAMES[-1])
        rows = plan({"researcher": agent}, stages)
        self.assertEqual([r["assignment"] for r in rows], ["disabled", "missing", "missing", "enabled"])
        self.assertEqual(rows[-1]["role"], "validator")
        self.assertEqual({r["owner"] for r in rows}, {"researcher"})
        self.assertRaises(ValueError, plan, {}, stages)

    def test_score_only_and_replacements(self):
        from plan_multi_skip import BOOK, recipe

        path = ROOT / "playbooks" / (BOOK + ".md")
        self.assertEqual(recipe(path, score_only=True), [NAMES[-1]])
        self.assertEqual(recipe(path, sources=["first-source", "second-source"], validator="another-score"),
                         ["first-source", "second-source", "another-score"])
        for sources in ([], ["duplicate", "duplicate"], ["../bad"], [NAMES[-1]]):
            self.assertRaises(ValueError, recipe, path, sources=sources)


class Native(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, DATASIFT_API_KEY="offline"))
        self.api = Account()

    def run_skill(self, **options):
        return native_trace.run("Pilot", account=self.api, **options)

    def test_cost_is_account_specific_and_estimate_never_grants_a_write(self):
        self.api.dry = {"count": 1, "dry_run": True}
        original = self.api._get
        addon = {"type": "unlimited_skiptracing", "active": True, "included_in_plan": True}
        with patch.object(self.api, "_get", lambda p: {"results": [addon]} if p.endswith("/addon/") else original(p)):
            plan = self.run_skill()
            self.assertEqual(plan["price"]["estimated_cost"], "0")
            self.assertIsNone(plan["price"]["cost"])
            self.assertFalse(plan["pilot_eligible"])
            with ds.Account.approved_plans([ds.plan_digest(plan)]):
                self.assertRaises(ds.CRMError, self.run_skill, commit=True, confirm=plan["confirm_code"])
            self.api.dry["cost"] = "0.25"
            self.assertEqual(self.run_skill()["price"]["estimated_cost"], "0.25")
            del self.api.dry["cost"]
            addon["active"] = False
            self.assertIsNone(self.run_skill()["price"]["estimated_cost"])
        self.assertFalse(self.api.sent)

    def test_covered_selection_requires_both_entitlements_and_approval(self):
        a = {"type": "unlimited_skiptracing", "active": True, "included_in_plan": True, "subscribed": True}
        settings = {"feature_flags": ["free-skiptracing"], "addons": ["unlimited_skiptracing"]}
        self.api.dry = {"count": 1, "dry_run": True}
        original = self.api._get
        args = {"exact_ids": [uid(1)], "accept_included": True}
        with patch.object(self.api, "me", return_value=settings), patch.object(
                self.api, "_get", lambda p: {"results": [a]} if p.endswith("/addon/") else original(p)):
            self.assertFalse(self.run_skill(accept_included=True)["pilot_eligible"])
            self.assertRaises(ds.CRMError, self.run_skill, exact_ids=[uid(2)])
            plan = self.run_skill(**args)
            self.assertTrue(plan["pilot_eligible"])
            self.assertRaises(ds.CRMError, self.run_skill, **args, commit=True, confirm=plan["confirm_code"])
            with ds.Account.approved_plans([ds.plan_digest(plan)]):
                a["subscribed"] = False
                self.assertRaises(ds.CRMError, self.run_skill, **args, commit=True, confirm=plan["confirm_code"])
                a["subscribed"] = True
                self.api.dry["cost"] = "0.01"
                self.assertRaises(ds.CRMError, self.run_skill, **args, commit=True, confirm=plan["confirm_code"])
                del self.api.dry["cost"]
                self.run_skill(**args, commit=True, confirm=plan["confirm_code"])
            self.assertEqual(self.api.sent[0]["query"]["must"]["properties"], [uid(1)])

    def test_count_only_receipt_keeps_job_without_reposting(self):
        plan = self.run_skill()
        receipt = {"number_of_records": 1, "cost": 0, "cost_per_owner": 0, "balance": 10}
        with ds.Account.approved_plans([ds.plan_digest(plan)]), patch.object(
                self.api, "_call", side_effect=[self.api.dry, receipt]) as calls:
            result = self.run_skill(commit=True, confirm=plan["confirm_code"])
        self.assertEqual(calls.call_count, 2)
        self.assertEqual(result["monitor"]["ids"], [uid(1)])
        self.assertFalse(result["complete"])
        self.assertNotIn("balance", result["monitor"])

    def test_no_call_before_approval(self):
        plan = self.run_skill()
        self.assertTrue(plan["pilot_eligible"])
        self.assertRaises(ds.CRMError, self.run_skill, commit=True, confirm=plan["confirm_code"])
        self.assertEqual(self.api.sent, [])

    def test_pilot_uses_only_query_and_count(self):
        plan = self.run_skill()
        with ds.Account.approved_plans([ds.plan_digest(plan)]):
            self.assertRaises(ds.CRMError, self.run_skill, commit=True, confirm="no")
            result = self.run_skill(commit=True, confirm=plan["confirm_code"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["state"], "pending")
        self.assertEqual(self.api.sent, [{"query": self.api.saved["filters"], "expected_count": 1}])

    def test_no_permission_change(self):
        plan = self.run_skill()
        with ds.Account.approved_plans([ds.plan_digest(plan)]), ds.Account.read_only("advice"):
            self.assertRaises(ds.ReadOnly, self.run_skill, commit=True, confirm=plan["confirm_code"])
        self.assertFalse(self.api.sent)

    def test_status_and_suppression_are_rechecked(self):
        for data in ({"status": "Ghosting Lead"}, {"tags": ["Recently Sold"]}, {"tags": ["Do Not Market"]},
                     {"owner": {"skiptraced": True}}, {"tags": [{"title": "SmartSkip Skipped"}]},
                     {"owner": {"skiptraced": False, "dnc": True}}, {"tags": None}, {"owner": {}}):
            with self.subTest(row=data), patch.dict(self.api.detail, data):
                self.assertRaises(ds.CRMError, self.run_skill)
        self.assertFalse(self.api.sent)

    def test_smaller_or_wider_and_unpriced(self):
        for value in ({}, {"count": 0}, {"count": 2}, {"count": 1, "number_of_records": 3}):
            self.api.dry = value
            self.assertRaises(ds.CRMError, self.run_skill)
        for cost in (None, "bad", "0.01", "NaN", "-5"):
            self.api.dry = {"count": 1, "cost": cost}
            plan = self.run_skill()
            self.assertFalse(plan["pilot_eligible"])
            with ds.Account.approved_plans([ds.plan_digest(plan)]):
                self.assertRaises(ds.CRMError, self.run_skill, commit=True, confirm=plan["confirm_code"])
        self.assertFalse(self.api.sent)

    def test_scope_drift_and_key_rotation(self):
        plan = self.run_skill()
        with ds.Account.approved_plans([ds.plan_digest(plan)]):
            with patch.dict(os.environ, DATASIFT_API_KEY="different"):
                self.assertRaises(ds.CRMError, self.run_skill, commit=True, confirm=plan["confirm_code"])
            self.api.rows = [uid(2)]
            self.assertRaises(ds.CRMError, self.run_skill, commit=True, confirm=plan["confirm_code"])
            self.api.after = [uid(3)]
            self.assertRaises(ds.CRMError, self.run_skill)
        self.assertFalse(self.api.sent)

    def test_covered_batch_requires_exact_identity_and_count(self):
        self.api.rows = [uid(1), uid(3)]
        self.api.dry = {"count": 2, "dry_run": True}
        args = {"exact_ids": list(self.api.rows), "accept_included": True, "limit": 2}
        original = self.api._get
        a = {"type": "unlimited_skiptracing", "active": True, "included_in_plan": True, "subscribed": True}
        settings = {"feature_flags": ["free-skiptracing"], "addons": ["unlimited_skiptracing"]}
        with patch.object(self.api, "me", return_value=settings), patch.object(
                self.api, "_get", lambda p: {"results": [a]} if p.endswith("/addon/") else original(p)):
            plan = self.run_skill(**args)
            self.assertTrue(plan["pilot_eligible"])
            with ds.Account.approved_plans([ds.plan_digest(plan)]):
                self.api.rows[1] = uid(4)
                self.assertRaises(ds.CRMError, self.run_skill, **args, commit=True, confirm=plan["confirm_code"])
                self.api.rows[1] = uid(3)
                settings["feature_flags"] = []
                self.assertRaises(ds.CRMError, self.run_skill, **args, commit=True, confirm=plan["confirm_code"])
                settings["feature_flags"] = ["free-skiptracing"]
                self.assertFalse(self.api.sent)
                receipt = self.run_skill(**args, commit=True, confirm=plan["confirm_code"])
            self.assertEqual(receipt["batch_scope"]["ids"], args["exact_ids"])
            self.assertEqual(self.api.sent[0]["query"]["must"]["properties"], self.api.rows)
            self.assertEqual(self.api.sent[0]["expected_count"], 2)

    def test_page_and_batch_ceiling(self):
        self.api.rows = [uid(i) for i in range(1, 102)]
        self.api.dry["count"] = 101
        self.assertRaises(ds.CRMError, self.run_skill)
        plan = self.run_skill(limit=101)
        self.assertEqual(len(plan["acts_on"]["ids"]), 101)
        with ds.Account.approved_plans([ds.plan_digest(plan)]):
            self.assertRaises(ds.CRMError, self.run_skill, limit=101, commit=True, confirm=plan["confirm_code"])
        self.api.rows[-1] = uid(1)
        self.assertRaises(ds.CRMError, self.run_skill, limit=101)
        self.assertFalse(self.api.sent)

    def test_no_account_wide_or_empty_filter(self):
        self.api.whole = 1
        self.assertRaises(ds.CRMError, self.run_skill)
        self.api.whole = 999
        self.api.saved["filters"] = {"must": {}}
        self.assertRaises(ds.CRMError, self.run_skill)

    def test_readback_private(self):
        self.api.detail.update(tags=["REISift Skipped"], owner={"skiptraced": True, "phones": ["2025550100"]})
        facts = native_trace.inspect_record(uid(1), account=self.api)
        self.assertEqual(facts["number_count"], 1)
        self.assertNotIn("2025550100", str(facts))


class ResultTags(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, DATASIFT_API_KEY="offline"))
        pilot = Account()
        plan = native_trace.run("Pilot", account=pilot)
        with ds.Account.approved_plans([ds.plan_digest(plan)]):
            self.receipt = native_trace.run("Pilot", account=pilot, commit=True, confirm=plan["confirm_code"])
        self.verified = {"trace_scope": dict(self.receipt["trace_scope"]), "outcome": "hit",
                         "numbers": ["2025550101", "+1 (202) 555-0101", "2025550102", "2025550103"]}
        self.api = native_trace.TraceAccount()
        self.phones = [{"number": "2025550100", "tags": []},
                       {"number": "2025550101", "tags": ["SmartSkip"], "status": "CORRECT"},
                       {"number": "2025550102", "tags": []},
                       {"number": "2025550103", "tags": ["DataSift", "Dial First"]}]
        self.row = {"uuid": uid(1), "tags": ["Prior"], "status": None,
                    "owner": {"uuid": uid(2), "skiptraced": True, "phones": self.phones}}
        self.job = {"uuid": uid(500), "type": "skip_trace", "total": 1, "processed": 1, "status": "completed"}
        self.calls = []
        self.path = f"{ds.API}/property/{uid(1)}/"
        self.ignore = False
        self.api._call = self.call

    def call(self, method, path, *, params=None, body=None, **kw):
        self.calls.append((method, path))
        if path == ds.API + "/activity/":
            self.assertEqual(params["type"], "skip_trace")
            return {"results": [self.job]}
        if method == "GET":
            self.assertEqual(path, self.path)
            return self.row
        self.assertEqual(method, "POST")
        if path == self.path + "add-phone-tag/":
            self.assertEqual(body, [{"number": n, "tags": ["DataSift"]} for n in ("2025550101", "2025550102")])
            if not self.ignore:
                for p in self.phones[1:3]:
                    p["tags"].append("DataSift")
        else:
            self.assertEqual(path, self.path + "add-tags/")
            self.assertEqual(body, {"tags": "REISift Skipped"})
            self.row["tags"].append(body["tags"])
        return {}

    def tag(self, **kwargs):
        return native_trace.tag_results(self.receipt, self.verified, account=self.api, **kwargs)

    def test_pending_three_hours_then_owner_link_after_restart(self):
        import trace_monitor as monitor
        start = monitor.epoch("2027-01-02 01:00:00")
        job = {"account": monitor.account_id(), "started": start, "ids": [uid(1)], "owners": [uid(2)]}
        event = {"event_type": "owner.sent.skiptrace", "timestamp": "2027-01-02 04:00:00",
                 "resource_type": "owner", "resource": uid(2),
                 "payload": {"attrs": {"activity": uid(500), "phones": ["2025550101"]}}}
        item = {**self.job, "created": "2027-01-02T01:00:01Z", "status": "processing",
                "meta": {"total_properties": 1, "final_cost": 0.0, "no_result": 0}}
        requests = []

        def read(path, *args):
            requests.append(path)
            if path.endswith("/activity/"):
                return {"results": [item]}
            if path.endswith("/logs/"):
                return {"results": [event]}
            return {"uuid": uid(1), "owner": {"uuid": uid(2), "skiptraced": True, "phones": self.phones}}

        def poll(t):
            return monitor.poll_native(json.loads(json.dumps(job)), account=self.api, now=start + t)

        with patch.object(self.api, "_get", read):
            for t, wait in ((0, 15), (180, 60), (10800, 300)):
                self.assertEqual(poll(t)["next_check"], start+t+wait)
            self.assertEqual(len(requests), 3)
            self.assertEqual(poll(86400)["state"], "timed_out")
            item["status"] = "complete"
            self.assertEqual(poll(11100)["items"][0]["numbers"], ["2025550101"])
            for wrong in ({"resource": uid(4)}, {"payload": {"attrs": {"activity": uid(9), "phones": []}}}):
                with patch.dict(event, wrong):
                    self.assertFalse(poll(11100)["complete"])
            with patch.dict(job, account="other"):
                self.assertFalse(poll(11100)["complete"])
            item["meta"]["final_cost"] = 0.5
            self.assertFalse(poll(11100)["complete"])
        self.assertFalse(self.calls)

    def test_native_live_status_and_incomplete_count(self):
        self.job["status"] = "complete"
        self.assertEqual(self.tag()["state"], "preview")
        self.job["processed"] = 0
        self.assertFalse(self.tag()["complete"])
        self.assertTrue(all(m == "GET" for m, _ in self.calls))

    def test_one_request_per_tag_type_and_no_repeat(self):
        preview = self.tag()
        self.assertEqual(preview["missing_phone_tags"], 2)
        self.assertNotIn("202555", str(preview))
        self.calls.clear()
        with ds.Account.approved_plans(preview["plan_ids"]):
            self.assertTrue(self.tag(commit=True)["complete"])
        self.assertEqual(self.calls, [("GET", ds.API + "/activity/"), ("GET", self.path),
                                     ("POST", self.path+"add-phone-tag/"), ("GET", self.path),
                                     ("POST", self.path+"add-tags/"), ("GET", self.path)])
        self.assertEqual(self.phones[0]["tags"], [])
        self.assertEqual(self.phones[1]["tags"], ["SmartSkip", "DataSift"])
        self.assertEqual(self.phones[1]["status"], "CORRECT")
        self.assertEqual(self.phones[3]["tags"], ["DataSift", "Dial First"])
        self.assertEqual(self.row["tags"], ["Prior", "REISift Skipped"])
        self.calls.clear()
        self.assertTrue(self.tag()["complete"])
        self.assertEqual(len(self.calls), 2)

    def test_pending_failed_partial_and_unrelated_use_only_feed(self):
        for change in ({"uuid": uid(501)}, {"type": "upload"}, {"processed": 0}, {"status": "failed"},
                       {"status": "processing"}, {"total": 2}):
            with self.subTest(change=change), patch.dict(self.job, change):
                self.calls.clear()
                self.assertFalse(self.tag(commit=True)["complete"])
                self.assertEqual(self.calls, [("GET", ds.API + "/activity/")])

    def test_missing_provenance_and_wrong_context(self):
        with patch.dict(self.verified, numbers=[]):
            self.assertEqual(self.tag()["state"], "needs_matched_results")
        with patch.dict(self.verified["trace_scope"], property=uid(22)):
            self.assertFalse(self.tag()["complete"])
        with patch.dict(os.environ, DATASIFT_API_KEY="other"):
            self.assertFalse(self.tag()["complete"])
        with patch.dict(self.row["owner"], uuid=uid(56)):
            self.assertRaises(ds.CRMError, self.tag)
        with patch.dict(self.verified, numbers=["2025550199"]):
            self.assertRaises(ds.CRMError, self.tag)
        self.assertFalse(any(m == "POST" for m, _ in self.calls))

    def test_no_hit_marks_only_the_property(self):
        self.verified.update(outcome="no_hit", numbers=[])
        preview = self.tag()
        self.assertEqual(len(preview["plan_ids"]), 1)
        with ds.Account.approved_plans(preview["plan_ids"]):
            self.assertTrue(self.tag(commit=True)["complete"])
        self.assertEqual([p for m, p in self.calls if m == "POST"], [self.path + "add-tags/"])

    def test_require_both_approvals_and_hold_unverified_readback(self):
        plans = self.tag()["plan_ids"]
        with ds.Account.approved_plans(plans[:1]):
            self.assertRaises(ds.CRMError, self.tag, commit=True)
        with ds.Account.approved_plans(plans):
            with patch.dict(self.verified, numbers=["2025550101"]):
                self.assertRaises(ds.CRMError, self.tag, commit=True)
            self.ignore = True
            self.assertEqual(self.tag(commit=True)["state"], "reconcile")
        self.assertEqual([p for m, p in self.calls if m == "POST"], [self.path + "add-phone-tag/"])

    def test_same_number_two_external_sources_preserve_tiers(self):
        number = "2025550103"
        hit = {"name": "Demo", "phones": [{"number": number}]}
        smart = smart_trace.reconcile(REF, {**REF, "status": "completed", "outcome": "match",
                                            "results_deleted": False, "results": [hit]})
        direct = direct_trace.reconcile("row-a", {
            "status": {"error": ""}, "input": {"custom_field1": "row-a"},
            "result_code": {"result_code": "CI"},
            "contacts": [{"names": [{"firstname": "Demo"}], "phones": [{"phonenumber": number}]}]})

        def fake(method, path, *, body=None, **kw):
            if method == "GET":
                return self.row
            if path == self.path + "add-phone-tag/":
                self.assertEqual(body, [{"number": number, "tags": [provider]}])
                self.phones[-1]["tags"].append(provider)
            else:
                self.assertEqual(path, self.path + "add-tags/")
                self.assertEqual(body, {"tags": provider + " Skipped"})
                self.row["tags"].append(body["tags"])
            return {}

        self.api._call = fake
        for provider, module, result in (("SmartSkip", smart_trace, smart), ("DirectSkip", direct_trace, direct)):
            scope = {**self.receipt["trace_scope"], "provider": provider, "subjects": 1, "activity": "row-a"}
            evidence = {"trace_scope": scope, "numbers": [number], "outcome": "hit"}
            preview = module.tag_results(scope, result, evidence, account=self.api)
            with ds.Account.approved_plans(preview["plan_ids"]):
                self.assertTrue(module.tag_results(scope, result, evidence, account=self.api, commit=True)["complete"])
            self.assertIn(provider + " Skipped", self.row["tags"])
            for update in ({"complete": False}, {"reference": "row-b"}, {"provider": "Other"}):
                self.assertFalse(module.tag_results(scope, {**result, **update}, evidence, account=self.api)["complete"])
            evidence["numbers"] = ["2025550100"]
            self.assertEqual(module.tag_results(scope, result, evidence, account=self.api)["state"],
                             "needs_matched_results")
        self.assertEqual(self.phones[-1]["tags"], ["DataSift", "Dial First", "SmartSkip", "DirectSkip"])
        self.assertEqual(self.phones[0]["tags"], [])

    def test_manual_output_and_already_tagged_property(self):
        import io

        self.row["tags"].append("DataSift Skipped")
        stream = io.StringIO()
        self.assertFalse(self.tag(csv_stream=stream)["complete"])
        self.assertEqual(stream.getvalue().splitlines(), ["Phone Number,Phone Tag",
                         "2025550101,DataSift", "2025550102,DataSift"])
        self.assertFalse(any(m == "POST" for m, _ in self.calls))
        with ds.Account.approved_plans(self.tag()["plan_ids"]):
            self.assertTrue(self.tag(commit=True)["complete"])
        self.assertEqual([p for m, p in self.calls if m == "POST"], [self.path + "add-phone-tag/"])


ROW = {"address": "1 Test St", "city": "Test", "state": "FL", "zip": "01234", "client_reference": "row-a"}
SID = "srch_" + "a" * 24
BID = "bat_" + "b" * 24
REF = {"id": SID, "client_reference": "row-a"}


class PresetFlow(unittest.TestCase):
    """Exercise real request builders and parsers against synthetic Records and JSON responses."""

    def setUp(self):
        self.enterContext(patch.dict(os.environ, DATASIFT_API_KEY="test", SMARTSKIP_KEY="smart",
                                     DIRECTSKIP_API_KEY="direct"))
        self.api = Account()
        self.api.detail.update(address={"street": "10 Test St", "state": "FL", "city": "Town", "zip5": "01234"})
        self.api.detail["owner"].update(first_name="Test", last_name="Example", total_phones=1,
                                         phones=[{"number": "2025550111", "tags": ["DataSift"]}],
                                         address={**self.api.detail["address"], "street": "99 Mail St"})
        self.api._call = self.crm
        self.posts = []
        self.http = []
        self.claims = set()
        self.saved = []
        self.transport = httpx.MockTransport(self.provider)
        self.smart = smartskip.SmartSkip(transport=self.transport)
        self.options = dict(limit=100, unit_cents=10, run_id=uid(10), account=self.api)

    def claim(self, key, plan):
        if key in self.claims:
            return False
        self.claims.add(key)
        return True

    def crm(self, method, path, *, body=None, **kw):
        if method == "GET":
            return self.api._get(path)
        self.assertEqual(method, "POST")
        self.posts.append(path)
        owner = self.api.detail["owner"]
        if path.endswith("/upsert-phones/"):
            self.assertEqual(path, f"{ds.API}/owner/{uid(2)}/upsert-phones/")
            self.assertEqual([p["number"] for p in body["phones"]], ["2025550102"])
            owner["phones"].extend(body["phones"])
            owner["total_phones"] = len(owner["phones"])
        elif path.endswith("/add-phone-tag/"):
            self.assertEqual([p["number"] for p in body], ["2025550111"])
            owner["phones"][0]["tags"].extend(body[0]["tags"])
        else:
            self.assertEqual(path, f"{ds.API}/property/{uid(1)}/add-tags/")
            self.api.detail["tags"].append(body["tags"])
        return {}

    def provider(self, req):
        self.http.append(req)
        body = json.loads(req.content) if req.content else {}
        if req.url.host == "api0.directskip.com":
            self.assertEqual(body["mailing_address"], "99 Mail St")
            self.assertEqual(body["property_address"], "10 Test St")
            return httpx.Response(200, json={"status": {"error": ""}, "result_code": {"result_code": "CI"},
                "input": {"custom_field1": body["custom_field_1"]},
                "contacts": [{"names": [{"firstname": "Test"}], "phones": [{"phonenumber": "2025550111"}],
                              "relatives": [{"name": "Sibling", "phones": [{"phonenumber": "2025550102"}]}]}]})
        self.assertEqual(req.url.host, "api.smartskip.io")
        if req.method == "POST":
            if req.url.path.endswith("/batches"):
                self.accepted = [{"id": f"rec_{n:024x}", "client_reference": r["client_reference"]}
                                 for n, r in enumerate(body["records"])]
                return httpx.Response(202, json={"data": {"id": BID, "records": self.accepted}})
            self.ref = {"id": SID, "client_reference": body["client_reference"]}
            return httpx.Response(202, json={"data": self.ref})
        hit = {"name": {"first": "Test"}, "phones": [{"number": "2025550111"}], "phone_count": 1,
               "relatives": [{"name": {"first": "Sibling"}, "phones": [{"number": "2025550102"}]}],
               "associates": [{"name": {"first": "Ignore"}, "phones": [{"number": "2025550199"}]}]}
        details = {"status": "completed", "results_deleted": False, "outcome": "match"}
        if "/searches/" in req.url.path:
            return httpx.Response(200, json={"data": {**self.ref, **details, "results": [hit]}})
        offset = int(req.url.params["offset"])
        self.assertEqual(req.url.params["limit"], "25")
        page = [{**r, **details, "result": {"record_count": 1, "results": [hit]}}
                for r in self.accepted[offset:offset+25]]
        if offset == 0:
            page[0].update(status="failed", outcome="failed", result=None)
            page[1].update(outcome="no_match", result={"record_count": 0, "results": []})
            page[2].update(result={"record_count": 1, "phone_count": 1})
        stop = offset + len(page)
        return httpx.Response(200, json={"data": {"id": BID, "status": "completed", "records": page,
                             "progress": {"total": len(self.accepted)},
                             "next_offset": stop if stop < len(self.accepted) else None}})

    def start(self, skill):
        preview = skill.run("Pilot", **self.options)
        self.assertNotIn("Test St", str(preview))
        self.assertEqual(preview["max_cents"], 10 * len(self.api.rows))
        extra = {"client": self.smart} if skill is smart_trace else {
            "transport": self.transport, "save_result": self.saved.append}
        with ds.Account.approved_plans([preview["plan_id"]]):
            return skill.run("Pilot", **self.options, approved_plan=preview["plan_id"],
                             claim_once=self.claim, **extra)

    def test_smartskip_100_records_four_pages_mixed_outcomes(self):
        self.api.rows = [uid(i) for i in range(1, 101)]
        job = self.start(smart_trace)
        results = smart_trace.check_run(job, client=self.smart)["items"]
        self.assertEqual(len(results), 100)
        self.assertEqual([r["result"]["state"] for r in results[:4]], ["failed", "no_match", "review", "match"])
        self.assertEqual([r["scope"]["property"] for r in results], self.api.rows)
        self.assertEqual([r.url.params["offset"] for r in self.http[1:]], ["0", "25", "50", "75"])
        self.assertEqual(len(self.http), 5)
        self.assertEqual(self.posts, [])

    def test_directskip_separate_json_per_subject(self):
        self.api.rows = [uid(1), uid(3)]
        results = self.start(direct_trace)["items"]
        self.assertEqual(self.saved, results)
        self.assertEqual(len(self.http), 2)
        self.assertNotEqual(results[0]["scope"]["activity"], results[1]["scope"]["activity"])
        self.assertRaises(ds.CRMError, self.start, direct_trace)
        self.assertEqual(len(self.http), 2)

    def verify_external(self, skill, source):
        job = self.start(skill)
        if skill is smart_trace:
            job = smart_trace.check_run(job, client=self.smart)
        item = job["items"][0]
        scope, result = item["scope"], item["result"]
        selection = {"trace_scope": scope, "numbers": ["2025550102", "2025550111"], "outcome": "hit",
                     "allow_new": True}

        def tag(**kwargs):
            return skill.tag_results(scope, result, selection, account=self.api, **kwargs)

        with patch.dict(selection, numbers=["2025550199"]):
            self.assertFalse(tag()["complete"])
        with patch.dict(self.api.detail["owner"], total_phones=30):
            self.assertRaises(ds.CRMError, tag)
        with patch.dict(selection, allow_new=False):
            self.assertRaises(ds.CRMError, tag)
        plan = tag()
        self.assertEqual(plan["new_phones"], 1)
        self.assertEqual(len(plan["plan_ids"]), 3)
        self.assertRaises(ds.CRMError, tag, commit=True)
        self.assertEqual(self.posts, [])
        with ds.Account.approved_plans(plan["plan_ids"]):
            self.assertTrue(tag(commit=True)["complete"])
        self.assertTrue(tag()["complete"])
        self.assertEqual(len(self.posts), 3)
        self.assertEqual(self.api.detail["tags"], [source + " Skipped"])
        self.assertEqual([p["tags"] for p in self.api.detail["owner"]["phones"]],
                         [["DataSift", source], [source]])

    def test_smartskip_single_through_new_and_existing_phones(self):
        self.verify_external(smart_trace, "SmartSkip")

    def test_directskip_single_through_new_and_existing_phones(self):
        self.verify_external(direct_trace, "DirectSkip")

    def test_single_property_intersects_preset_for_all_three(self):
        self.api.rows = [uid(i) for i in range(1, 414)]
        self.api._call = Account._call.__get__(self.api)
        original = self.api._search

        def scoped(must, **kw):
            self.assertEqual(must, {"all_lists": [uid(300)], "properties": [uid(2)]})
            return 1, [{"uuid": uid(2)}]

        for skill in (native_trace, smart_trace, direct_trace):
            with patch.object(self.api, "_search", scoped):
                preview = skill.run("Pilot", account=self.api, pilot_property=uid(2))
                self.assertEqual(preview.get("records", preview.get("searches")), 1)
                if skill is native_trace:
                    self.assertEqual(preview["body"]["query"]["must"]["properties"], [uid(2)])
            self.assertRaises(ds.CRMError, skill.run, "Pilot", account=self.api, pilot_property=uid(2))
            with patch.object(self.api, "_search", return_value=(1, [{"uuid": uid(3)}])):
                self.assertRaises(ds.CRMError, skill.run, "Pilot", account=self.api, pilot_property=uid(2))
            self.assertEqual(self.api._search, original)
        self.assertNotIn("properties", self.api.saved["filters"]["must"])
        self.assertFalse(self.api.sent)
        self.assertFalse(self.http)

    def test_unconfirmed_empty_directskip_is_never_a_completion(self):
        raw = {"input": {"custom_field1": "r"}, "status": {"error": ""}, "contacts": [], "result_code": []}
        result = direct_trace.reconcile("r", raw)
        self.assertEqual(result["reason"], "empty_unconfirmed")
        self.assertFalse(result["complete"])

    def test_wrong_provider_key_and_incomplete_filters_are_held(self):
        for skill, key in ((smart_trace, "SMARTSKIP_KEY"), (direct_trace, "DIRECTSKIP_API_KEY")):
            plan = skill.run("Pilot", **self.options)
            with ds.Account.approved_plans([plan["plan_id"]]), patch.dict(os.environ, {key: "changed"}):
                self.assertRaises(ds.CRMError, skill.run, "Pilot", **self.options,
                                  approved_plan=plan["plan_id"], claim_once=self.claim)
        with patch.dict(self.api.saved["filters"], must_not={"tags": ["do not market"]}):
            for skill in (smart_trace, direct_trace, native_trace):
                self.assertRaises(ds.CRMError, skill.run, "Pilot", account=self.api)
        self.assertFalse(self.claims)

    def test_no_submission_on_changed_inputs_or_missing_approval(self):
        for skill in (smart_trace, direct_trace):
            preview = skill.run("Pilot", **self.options)
            with ds.Account.approved_plans([preview["plan_id"]]):
                with patch.dict(self.api.detail["owner"], last_name="Changed"):
                    self.assertRaises(ds.CRMError, skill.run, "Pilot", **self.options,
                                      approved_plan=preview["plan_id"], claim_once=self.claim)
                with patch.dict(self.api.detail, tags=["Do Not Market"]):
                    self.assertRaises(ds.CRMError, skill.run, "Pilot", **self.options)
                with ds.Account.read_only("advice"):
                    self.assertRaises(ds.ReadOnly, skill.run, "Pilot", **self.options,
                                      approved_plan=preview["plan_id"], claim_once=self.claim)
        self.assertFalse(self.claims)
        self.assertFalse(self.http)


class Families(unittest.TestCase):
    def setUp(self):
        import trace_family as family
        self.family = family
        self.enterContext(patch.object(family, "account_id", return_value="fixture"))
        self.enterContext(patch.dict(os.environ, DATASIFT_API_KEY="offline"))
        self.day = "2027-01-01"
        self.phones = []
        self.notes = []
        self.row = dict(uuid=uid(1), status=None, tags=[], owner=dict(
            uuid=uid(2), first_name="Ana", last_name="Example", phones=self.phones, total_phones=0))
        self.api = family.TraceAccount()
        self.api._call = self.request
        self.n = "2025550100"
        self.smart = self.item("SmartSkip", people=[
            dict(name={"first": "Ana", "last": "Example"}, phones=[]),
            dict(name="Mia Example", relationship="child", phones=[dict(number=self.n)],
                 address={"street": "Test Rd", "city": "Test", "state": "FL"}),
            dict(name="Pat Example", relationship="in_law", phones=[dict(number=self.n)]),
            dict(name="John Example", relationship="sibling", phones=[])], excluded=["Excluded Example"])
        self.direct = self.item("DirectSkip", names=[{"firstname": "Ana", "lastname": "Example"}],
                                phones=[], relatives=[dict(name="Mia Example", phones=[dict(phonenumber=self.n)])])

    def item(self, source, **details):
        return dict(scope=dict(account="fixture", provider=source, property=uid(1), owner=uid(2),
                               subjects=1, activity=source),
                    result=dict(provider=source, complete=True, state="match", reference=source, **details))

    def request(self, method, path, *, body=None, **kw):
        if method == "GET":
            if path.endswith("/message/"):
                return {"results": self.notes}
            return json.loads(json.dumps(self.row))
        if path.endswith("/upsert-phones/"):
            self.phones.extend(body["phones"])
            self.row["owner"]["total_phones"] = len(self.phones)
        elif path.endswith("/message/"):
            self.notes.append(body)
        elif path.endswith("/add-phone-tag/"):
            self.phones[0]["tags"].extend(body[0]["tags"])
        elif path.endswith("/add-tags/"):
            self.row["tags"].append(body["tags"])
        else:
            self.fail("Unexpected write")
        return {}

    def test_roles_and_fallback(self):
        from unittest.mock import Mock
        for guess, labels in (("male", ["Son", "Brother", "Father", "Husband"]),
                              ("mostly_female", ["Daughter", "Sister", "Mother", "Wife"]),
                              ("andy", ["Child", "Sibling", "Parent", "Spouse"])):
            detector = Mock()
            detector.get_gender.return_value = guess
            with patch.object(self.family, "_lookup", return_value=detector):
                self.assertEqual([self.family.relationship(t, "Test") for t in
                                  ("child", "sibling", "parent", "spouse")], labels)
                self.assertEqual(self.family.relationship("unknown", "Test"), "Relative")

    def test_combined_one_note_and_shared_tags(self):
        from plan_multi_skip import finish_record
        from unittest.mock import Mock
        detector = Mock()
        detector.get_gender.side_effect = lambda s: "female" if s == "MIA" else "male"
        self.enterContext(patch.object(self.family, "_lookup", return_value=detector))
        self.phones.append(dict(number=self.n, tags=["Dial First"], status="UNKNOWN"))
        self.row["owner"]["total_phones"] = 1
        def finish(**kwargs):
            return finish_record([self.direct, self.smart], self.day, account=self.api, **kwargs)
        plan = finish()
        self.assertIn("Daughters of ANA EXAMPLE:", plan["message"])
        self.assertIn("JOHN EXAMPLE — no phones", plan["message"])
        self.assertIn("TEST RD, TEST, FL", plan["message"])
        self.assertEqual(plan["message"].count("MIA EXAMPLE"), 1)
        self.assertNotIn(self.n, plan["message"])
        self.assertRaises(ds.CRMError, finish, commit=True)
        self.assertFalse(self.notes)
        with ds.Account.approved_plans(plan["plan_ids"]):
            self.assertEqual(finish(commit=True, claim_once=lambda *a: True)["state"], "verified")
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(set(self.phones[0]["tags"]), {"Dial First", "Daughter", "In-Law", "SmartSkip", "DirectSkip"})
        self.assertFalse(finish()["plan_ids"])

    def test_each_source_can_finish_alone(self):
        for module, item in ((smart_trace, self.smart), (direct_trace, self.direct)):
            with self.subTest(module=module.__name__):
                self.phones.clear()
                self.row["owner"]["total_phones"] = 0
                self.row["tags"].clear()
                self.notes.clear()
                plan = module.finish_record(item, self.day, account=self.api)
                self.assertTrue(plan["message"].startswith(item["scope"]["provider"]+" — "))
                with ds.Account.approved_plans(plan["plan_ids"]):
                    module.finish_record(item, self.day, account=self.api, commit=True, claim_once=lambda *a: True)
                self.assertEqual(len(self.notes), 1)
                self.assertEqual(len(self.phones), 1)
                if module == direct_trace:
                    self.assertIn("Relative", self.phones[0]["tags"])
                    self.assertNotIn("TEST RD", self.notes[0]["message"])

    def test_missing_name_no_invented_role(self):
        self.direct["result"]["relatives"][0]["name"] = None
        p = direct_trace.finish_record(self.direct, self.day, account=self.api)
        self.assertIn("UNNAMED RELATIVE — 0100", p["message"])
        self.assertIn("Relative", p["phone_tags"][self.n])

    def test_hold_wrong_owner_or_unscored_overflow(self):
        with patch.dict(self.smart["scope"], owner=uid(9)):
            self.assertRaises(ds.CRMError, smart_trace.finish_record, self.smart, self.day, account=self.api)
        self.phones.extend(dict(number=str(2025550200+j), tags=[]) for j in range(30))
        self.row["owner"]["total_phones"] = 30
        self.assertRaises(ds.CRMError, smart_trace.finish_record, self.smart, self.day, account=self.api)

    def test_best_30_and_safe_replacement(self):
        nums = [str(2025550200+j) for j in range(32)]
        tiers = dict.fromkeys(nums, "Dial First")
        tiers[nums[0]], tiers[nums[1]] = "Drop", "Dial Fourth"
        keep, out, _ = self.family.rank(set(nums), set(), tiers, set(), {})
        self.assertEqual(keep, set(nums[2:]))
        self.assertEqual(set(out), set(nums[:2]))
        keep, out, review = self.family.rank(set(nums), set(nums[:30]), tiers, set(), {})
        self.assertEqual(keep, set(nums[:30]))
        self.assertEqual(set(review), set(nums[30:]))
        tiers = dict.fromkeys(nums, "Dial Second")
        keep, _, _ = self.family.rank(set(nums), set(nums[:28]), tiers, {nums[-1]},
                                      {nums[-2]: {"SmartSkip", "DirectSkip"}})
        self.assertEqual(keep, set(nums[:28]+nums[-2:]))

    def test_over_cap_writes_only_highest_ranked_remaining(self):
        self.phones.extend(dict(number=str(2025550200+j), tags=[]) for j in range(29))
        self.row["owner"]["total_phones"] = 29
        numbers = ["2025550111", "2025550112", self.n]
        self.direct["result"]["phones"] = [{"phonenumber": n} for n in numbers]
        scores = {n: dict(complete=True, score=v, tier=number_score.tier(v), line_type="MOBILE")
                  for n, v in zip(numbers, (14, 35, 95), strict=True)}
        def finish(**kwargs):
            return direct_trace.finish_record(self.direct, self.day, scores=scores, account=self.api, **kwargs)
        plan = finish()
        self.assertEqual(set(plan["omitted"]), set(numbers[:2]))
        with ds.Account.approved_plans(plan["plan_ids"]):
            finish(commit=True, claim_once=lambda *a: True)
        self.assertEqual(len(self.phones), 30)
        self.assertEqual(self.phones[-1]["number"], self.n)
        self.assertIn("Dial First", self.phones[-1]["tags"])


class Providers(unittest.TestCase):
    def test_voip_and_shared_disconnected_hold(self):
        phone = "2025550101"
        result = {"score": 100, "tier": "Dial First", "line_type": "FIXEDVOIP", "complete": True}
        self.assertEqual(number_score.record_type(result["line_type"]), "LANDLINE")
        self.assertEqual(number_score.tag_preview([phone], {phone: result})["phone_tags"][phone], "Dial First")
        held = number_score.tag_preview([phone], {phone: result}, held=[phone])
        self.assertIsNone(held["property_tag"])
        self.assertFalse(held["phone_tags"])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, SMARTSKIP_KEY="dummy", DIRECTSKIP_API_KEY="dummy",
                                     TRESTLE_API_KEY="dummy"))
        self.calls = []
        self.responses = []

        def fake(req):
            self.calls.append(req)
            code, data = self.responses.pop(0)
            return httpx.Response(code, json=data, headers={"Retry-After": "7"})

        self.transport = httpx.MockTransport(fake)
        self.client = smartskip.SmartSkip(transport=self.transport)

    def test_submit_and_poll(self):
        self.responses = [(200, {"data": {"version": "v1"}}), (202, {"data": REF}),
                          (200, {"data": {**REF, "status": "running"}})]
        self.assertEqual(self.client.status()["version"], "v1")
        self.assertEqual(smart_trace.preview(ROW)["searches"], 1)
        receipt = smart_trace.submit(self.client, {**ROW, "notes": "private"}, approved_request=ROW, key="stable")
        self.assertFalse(smart_trace.reconcile(receipt, self.client.search(SID))["complete"])
        req = self.calls[1]
        self.assertEqual(str(req.url), "https://api.smartskip.io/v1/searches")
        self.assertEqual(req.headers["Authorization"], "Bearer dummy")
        self.assertEqual(req.headers["Idempotency-Key"], "stable")
        self.assertEqual(json.loads(req.content), ROW)
        self.assertEqual(self.calls[-1].url.path, "/v1/searches/" + SID)

    def test_retry_information_without_blind_retries(self):
        for status in (401, 402, 409, 429, 503, 302):
            self.responses.append((status, {"error": {"message": "private"}}))
            with self.assertRaises(ProviderError) as e:
                self.client.submit(ROW, idempotency_key="stable")
            self.assertNotIn("private", str(e.exception))
            self.assertEqual(e.exception.status, status)
            self.assertEqual(e.exception.retry_after, 7)
        self.assertEqual(len(self.calls), 6)

    def test_refuses_mismatched_and_duplicate_jobs(self):
        with self.assertRaises(ValueError):
            smart_trace.submit(self.client, ROW, approved_request={}, key="a")
        for records in ([], [ROW, ROW], [ROW] * 101):
            self.assertRaises(ValueError, self.client.submit_batch, records, idempotency_key="same")
        self.assertRaises(ValueError, self.client.submit, ROW, idempotency_key="bad key")
        self.assertRaises(ProviderError, self.client.search, "bad/id")
        self.assertEqual(self.calls, [])

    def test_all_pages_match_receipts(self):
        refs = [{"id": f"rec_{n:024x}", "client_reference": str(n)} for n in range(26)]
        rows = [{**ROW, "client_reference": r["client_reference"]} for r in refs]
        done = [{**r, "status": "completed"} for r in refs]
        self.responses = [(202, {"data": {"id": BID, "records": refs}})]
        for records, offset in ((done[:25], 25), (done[25:], None)):
            self.responses.append((200, {"data": {"id": BID, "status": "completed", "records": records,
                                                  "next_offset": offset}}))
        receipt = self.client.submit_batch(rows, idempotency_key="batch")
        self.assertEqual(self.client.batch(receipt)["records"], done)
        self.assertEqual(self.calls[-1].url.params["offset"], "25")

    def test_missing_page_fails_closed(self):
        record = {**REF, "id": "rec_" + "1" * 24}
        self.responses = [(200, {"data": {"id": BID, "records": [{**record, "status": "completed"}],
                                          "status": "completed", "next_offset": 0}})]
        self.assertRaises(ProviderError, self.client.batch, {"id": BID, "records": [record]})

    def test_provider_relative_shapes_keep_addresses_separate(self):
        address = {"full": "Example", "street": "Test", "city": "Demo", "state": "FL",
                   "zip": "00000", "first_seen": "2022", "last_seen": "2026"}
        phone = {"number": "2025550100", "type": "mobile", "disconnected": None}
        person = {"name": {"first": "Test", "last": "Person"}, "relationship": "child",
                  "phones": [phone], "address": address}
        hit = {"name": {"first": "A"}, "phones": [], "relatives": [person, {**person, "address": None}]}
        data = {**REF, "status": "completed", "outcome": "match", "results_deleted": False, "results": [hit]}
        people = smart_trace.reconcile(REF, data)["people"]
        self.assertEqual(people[1]["address"], address)
        self.assertEqual(people[1]["phones"], [phone])
        self.assertIsNone(people[2]["address"])
        contact = {"names": [{"firstname": "A"}], "confirmed_address": [address],
                   "relatives": [{"name": "Test Person", "age": 55,
                                  "phones": [{"phonenumber": "2025550100", "phonetype": "mobile"}]}]}
        raw = {"input": {"custom_field1": "r"}, "status": {"error": ""}, "contacts": [contact],
               "result_code": {"result_code": "CI"}}
        result = direct_trace.reconcile("r", raw)
        self.assertEqual(result["subject_addresses"], [address])
        self.assertNotIn("address", result["relatives"][0])
        self.assertEqual(result["relatives"][0]["phones"][0]["phonenumber"], phone["number"])

    def test_subject_relatives_and_exclusions(self):
        hit = {"name": {"first": "A"}, "phones": [], "relatives": [{"name": "B", "relationship": "child"}],
               "associates": [{"name": "C", "phones": ["hidden"]}]}
        data = {**REF, "status": "completed", "outcome": "match", "results_deleted": False, "results": [hit]}
        out = smart_trace.reconcile(REF, data)
        self.assertEqual(len(out["people"]), 2)
        self.assertEqual(out["excluded"], ["C"])
        self.assertNotIn("hidden", str(out))
        for change in ({"results_deleted": True}, {"results": [hit, hit]}, {"status": "failed"}):
            self.assertFalse(smart_trace.reconcile(REF, {**data, **change})["complete"])
        self.assertEqual(smart_trace.reconcile(REF, {**data, "outcome": "no_match", "results": None})["state"], "no_match")
        self.assertRaises(ValueError, smart_trace.reconcile, REF, {**data, "client_reference": "different"})

    def test_directskip_confirmation_and_errors(self):
        row = dict.fromkeys(directskip.REQUIRED, "demo")
        approval = directskip.prepare(row)
        self.assertEqual(direct_trace.preview(row)["searches"], 1)
        result = {"status": {"error": ""}, "input": {"custom_field1": "demo"},
                  "result_code": {"result_code": "CI"}, "contacts": [{"names": [{"firstname": "Example"}]}]}
        self.responses = [(200, result), (200, {"status": {"error": "private"}})]
        out = direct_trace.submit(row, approved_request=approval, transport=self.transport)
        self.assertTrue(out["complete"])
        self.assertEqual(json.loads(self.calls[0].content)["custom_field_1"], "demo")
        self.assertFalse(direct_trace.reconcile("demo", {**result, "result_code": {"result_code": "AB2"}})["complete"])
        self.assertRaises(ValueError, direct_trace.reconcile, "other", result)
        self.assertRaises(ProviderError, directskip.search, row, transport=self.transport)
        self.assertEqual(len(self.calls), 2)

    def test_validator_uses_tier_as_phone_tag_and_requires_complete_property(self):
        a, b = "2025550100", "2025550101"
        results = {a: {"score": 88, "tier": "Dial First", "line_type": "MOBILE", "complete": True}}
        self.assertIsNone(number_score.tag_preview([], results)["property_tag"])
        partial = number_score.tag_preview([a, b], results)
        self.assertIsNone(partial["property_tag"])
        self.assertEqual(partial["phone_tags"], {a: "Dial First"})
        self.assertEqual(partial["pending"], 1)
        results[b] = {"score": 0, "tier": "Drop", "line_type": "LANDLINE", "complete": True}
        plan = number_score.tag_preview([a, "+1 (202) 555-0100", b], results)
        self.assertEqual(plan["property_tag"], "TrestleIQ Scored")
        self.assertEqual(plan["phone_tags"], {a: "Dial First", b: "Drop"})
        for invalid in ({"score": None}, {"tier": "Dial Third"}, {"complete": False}, {"line_type": ""}):
            with patch.dict(results[b], invalid):
                self.assertIsNone(number_score.tag_preview([a, b], results)["property_tag"])

    def test_scoring_price_deduplicates_before_using_fractional_cents(self):
        phones = ["2025550100", "+1 (202) 555-0100", "2025550101", "2025550102"]
        self.assertEqual(number_score.preview(phones, unit_usd="0.015")["estimated_usd"], "0.045")
        self.assertIsNone(number_score.preview(phones)["estimated_usd"])
        self.assertRaises(ValueError, number_score.preview, phones, unit_usd="-0.01")

    def test_tiers_dedup_and_incomplete_results(self):
        self.assertEqual(number_score.preview(["+1 (202) 555-0100", "2025550100"])["unique_numbers"], 1)
        for rank, low in enumerate((0, 21, 41, 61, 81)):
            for score in (low, (rank+1)*20):
                self.assertEqual(number_score.tier(score),
                                 ["Drop", "Dial Fourth", "Dial Third", "Dial Second", "Dial First"][rank])
        for invalid in (None, -1, True, 101):
            self.assertEqual(number_score.tier(invalid), "Unscored")
        self.responses = [(200, {"activity_score": 85, "line_type": "Mobile"}), (200, {"line_type": "Mobile"})]
        for expected in (True, False):
            answer = number_score.score_one("2025550100", approved_number="2025550100", transport=self.transport)
            self.assertEqual(answer["complete"], expected)
            self.assertNotIn("2025550100", str(answer))
        self.assertEqual(self.calls[0].url.params["phone"], "2025550100")

    def test_settings_and_cases(self):
        from ab_test_skill import validate
        rows = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        for name in ("SMARTSKIP_KEY", "DIRECTSKIP_API_KEY", "TRESTLE_API_KEY"):
            self.assertIn(name + "=", rows)
        for folder in FOLDERS:
            validate(yaml.safe_load((folder / "ab_cases.yaml").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
