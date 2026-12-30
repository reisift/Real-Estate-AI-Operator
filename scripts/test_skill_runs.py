"""Offline: each live skill's own script, run through the installed adapter on a synthetic account.

These are the tests reference/skill-tests.yaml names for skills nothing else runs end to end. Only
the HTTP layer is fake. Reads come from the tables below, writes are recorded, and anything the
tables don't expect fails the test.
Run: python scripts/test_skill_runs.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import datasift_account as client  # noqa: E402
import market_packet  # noqa: E402

from app import config, skills, state, usage  # noqa: E402
from app.registry import load_agents  # noqa: E402
import starter_team  # noqa: E402

NOW = datetime.now(timezone.utc)


def uid(n: int) -> str:
    return f"aaaaaaaa-0000-0000-0000-{n:012d}"


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%d")


def rows(items: list) -> dict:
    return {"count": len(items), "results": items}


def setUpModule():
    starter_team.use()


class Synthetic(unittest.TestCase):
    """`self.api` and `self.map` answer reads by path. `self.writes` is every change that left the client."""

    agent = ""

    def setUp(self):
        self.agents = load_agents()
        self.api: dict = {}
        self.map: dict = {}
        self.writes: list[tuple] = []
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL="", ANTHROPIC_API_KEY=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch.dict(os.environ, {"DATASIFT_API_KEY": "synthetic"}),
                  patch.dict(client._catalog, {}, clear=True),
                  patch("dotenv.load_dotenv", return_value=False),
                  patch.object(market_packet, "CACHE", cache),
                  patch.object(client.Account, "request", self._request()),
                  patch.object(client.Account, "_map", self._map_request()),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))):
            self.enterContext(p)

    def _request(self):
        def request(acct, path, *, method="GET", body=None, params=None, method_override=None, **_):
            client._hold_read_only(method, path, body, as_get=method_override == "GET")
            return self.answer(self.api, path, "GET" if method_override == "GET" else method, body, params)
        return request

    def _map_request(self):
        def request(acct, path, *, method="GET", body=None, params=None):
            client._hold_read_only(method, path, body)
            read = "GET" if method == "POST" and "search" in path else method
            return self.answer(self.map, path, read, body, params)
        return request

    def answer(self, table, path, method, body, params):
        if method != "GET":
            self.writes.append((method, path, body))
            return {"uuid": uid(999), "id": 999, **(body or {})}
        key = path.removeprefix("/api/internal")
        if key not in table:
            raise client.CRMError(f"HTTP 404 on GET {path}")
        found = table[key]
        got = found(body, params) if callable(found) else found
        if isinstance(got, dict) and isinstance(got.get("results"), list) and params:
            start = int(params.get("offset") or 0)
            return {**got, "results": got["results"][start:start + int(params.get("limit") or 1000)]}
        return got

    def call(self, tool_name, **args):
        tool = next(t for t in skills.tools_for(self.agents[self.agent]) if t.name == tool_name)
        with usage.scope({"operator_id": "op", "text": "Run it."}):
            out, is_error = skills.run_tool(tool, args)
        return json.loads(out), is_error


BOARDS = [{"uuid": uid(1), "title": "Lead Management"}, {"uuid": uid(2), "title": "Acquisitions"}]
USER = {"uuid": uid(50), "first_name": "Sam", "last_name": "Rivera"}


class Boards(Synthetic):
    """The Lead Management and Acquisitions boards, one card per case the audits must tell apart."""

    agent = "roma"

    def board(self, number: int, phases: dict[str, list[dict]]) -> None:
        columns = []
        for n, (title, cards) in enumerate(phases.items()):
            column = {"uuid": uid(number * 100 + n), "title": title}
            columns.append(column)
            self.api[f"/siftline/board/column/{column['uuid']}/card/"] = rows(
                [{"uuid": uid(900 + n), "created": f"{ago(1)}T12:00:00Z", "prop": c} for c in cards])
        self.api[f"/siftline/board/{uid(number)}/"] = {"uuid": uid(number), "columns": columns}
        self.api[f"/siftline/board/{uid(number)}/column/"] = rows(columns)

    def lead(self, n: int, street: str, status: str, *, task: str = "", logs: list | None = None,
             due: float = -2, phone: str = "CORRECT", assigned: bool = True, notes: int = 1) -> dict:
        prop = {"uuid": uid(n), "address": {"street": street, "city": "Example City"}, "status": status,
                "assigned_to": USER if assigned else None}
        base = f"/property/{uid(n)}"
        self.api[f"{base}/"] = {**prop, "owner": {"primary_phone": "5550100", "phones": [
            {"number": "5550100", "status": phone}]}}
        self.tasks[uid(n)] = [{"title": task, "completed": None, "assigned_to_user": USER,
                               "due_date": f"{ago(due)}T12:00:00Z"}] if task else []
        self.api[f"{base}/message/"] = rows([{"message": "Intake"}] * notes)
        self.api[f"{base}/logs/"] = rows(logs or [])
        return prop

    def setUp(self):
        super().setUp()
        self.tasks: dict[str, list] = {}
        self.api.update({
            "/siftline/board/": rows(BOARDS),
            "/task/": lambda _, params: rows(self.tasks[params["property"]]),
            "/status/": rows([{"title": t} for t in ("New Lead", "Cold", "Warm", "Hot", "Not Interested")]),
            "/global-status/": [{"title": "New Lead", "statuses": ["new_lead"]}],
            "/task-preset/": rows([{"title": t} for t in (
                "Call New Lead", "Warm Follow Up", "Hot Follow Up", "Make Offer", "Offer Follow Up", "Send Contract")]),
            "/property/": rows([]),
        })


class HygieneAudits(Boards):
    def flags(self, result):
        return {row["address"].split(",")[0]: row["flags"] for row in result["fix_first"]}

    def test_acquisitions_audit_finds_each_planted_problem_and_no_others(self):
        offer = [{"event_type": "property.offer.updated",
                  "payload": {"property": {"status": ["sent", "refused"], "offer_amount": 150000}}}]
        sent = [{"event_type": "property.offer.created", "payload": {"property": {"status": "sent", "offer_amount": 90000}}}]
        self.board(1, {"New Lead": []})
        self.board(2, {
            "Make Offer": [self.lead(11, "1 Clean St", "Hot", task="Make Offer"), self.lead(12, "2 No Task St", "Warm")],
            "Offer Follow Up": [self.lead(13, "3 No Offer St", "Hot", task="Offer Follow Up"),
                                self.lead(14, "4 Rejected St", "Hot", task="Offer Follow Up", logs=offer),
                                self.lead(15, "5 Good Offer St", "Hot", task="Offer Follow Up", logs=sent)],
            "Offer Accepted": [self.lead(16, "6 Gone St", "Not Interested", task="Send Contract", logs=[
                {"event_type": "property.offer.updated", "payload": {"property": {"status": "accepted"}}}])],
        })
        result, is_error = self.call("acq_hygiene_audit")
        self.assertFalse(is_error, result)
        self.assertEqual((result["board"], result["cards"], result["flagged"]), ("Acquisitions", 6, 4))
        self.assertEqual(result["phase_counts"], {"Make Offer": 2, "Offer Follow Up": 3, "Offer Accepted": 1})
        self.assertEqual(self.flags(result), {
            "2 No Task St": ["MISSING_TASK"], "3 No Offer St": ["NO_OFFER_TRACKED"],
            "4 Rejected St": ["OFFER_PHASE_MISMATCH"], "6 Gone St": ["TERMINAL_STATUS_ON_BOARD"]})
        self.assertEqual(result["api_errors"], [])
        self.assertEqual(self.writes, [], "the audit is read-only")

    def test_a_missing_board_is_a_failure_not_a_clean_report(self):
        self.api["/siftline/board/"] = rows([{"uuid": uid(9), "title": "Rentals"}])
        for tool in ("acq_hygiene_audit", "lm_hygiene_audit", "lead_management_kpi_qa"):
            with self.subTest(tool=tool):
                result, is_error = self.call(tool)
                self.assertTrue(is_error)
                self.assertNotIn("flagged", result)
                self.assertIn("board", result["error"])

    def test_an_unreadable_record_is_reported(self):
        self.board(1, {"New Lead": []})
        self.board(2, {"Make Offer": [self.lead(11, "1 Clean St", "Hot", task="Make Offer")]})
        del self.api["/task/"]
        result, _ = self.call("acq_hygiene_audit")
        self.assertTrue(any("tasks 1 Clean St" in e for e in result["api_errors"]), result["api_errors"])

    def test_lead_management_audit_finds_each_planted_problem_and_no_others(self):
        self.board(2, {"Make Offer": []})
        self.board(1, {
            "New Lead": [self.lead(21, "1 Clean St", "New Lead", task="Call New Lead"),
                         self.lead(22, "2 No Phone St", "New Lead", task="Call New Lead", phone="WRONG")],
            "Warm": [self.lead(23, "3 Wrong Phase St", "Hot", task="Warm Follow Up"),
                     self.lead(24, "4 No Notes St", "Warm", task="Warm Follow Up", notes=0)],
        })
        self.api["/property/"] = rows([self.lead(25, "5 Orphan St", "New Lead", task="Call New Lead"),
                                       self.lead(26, "6 Not A Lead St", "Sold")])
        result, is_error = self.call("lm_hygiene_audit")
        self.assertFalse(is_error, result)
        self.assertEqual((result["board"], result["cards"], result["flagged"]), ("Lead Management", 4, 4))
        self.assertEqual(self.flags(result), {
            "2 No Phone St": ["NO_PRIMARY_NUMBER"], "3 Wrong Phase St": ["STATUS_PHASE_MISMATCH"],
            "4 No Notes St": ["QUALIFIED_NO_NOTES"], "5 Orphan St": ["ORPHAN_LEAD"]})
        self.assertEqual(self.writes, [])


class LeadManagementKpi(Boards):
    def test_counts_flags_and_yesterdays_new_lead(self):
        settings = self.agents[self.agent].skills_dir / "lead-management-kpi-qa" / "config.json"
        zone = ZoneInfo(json.loads(settings.read_text(encoding="utf-8")).get("timezone") or "America/New_York")
        noon = NOW.astimezone(zone).replace(hour=12) - timedelta(days=1)
        yesterday = noon.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        came_in = [{"event_type": "property.status.updated", "timestamp": yesterday, "source": "web",
                    "payload": {"property": {"status": ["", "New Lead"]}}}]
        self.board(2, {"Make Offer": []})
        self.board(1, {
            "New Lead": [self.lead(31, "1 Clean St", "New Lead", task="Call New Lead", logs=came_in),
                         self.lead(32, "2 No Task St", "New Lead")],
            "Hot": [self.lead(33, "3 Hot St", "Hot", task="Hot Follow Up")],
        })
        result, is_error = self.call("lead_management_kpi_qa")
        self.assertFalse(is_error, result)
        metrics = result["metrics"]
        self.assertEqual(metrics["total_leads"], 3)
        self.assertEqual(metrics["buckets"], {"New Lead": 2, "Qualified": 1})
        self.assertEqual(metrics["qualified"], {"cold": 0, "warm": 0, "hot": 1})
        self.assertEqual({k: v for k, v in metrics["qa"].items() if v}, {"MISSING_TASK": 1})
        self.assertEqual((metrics["window"]["new_in"], metrics["window"]["sources"]), (1, {"web": 1}))
        self.assertEqual([r["address"] for r in result["fix_first"]], ["2 No Task St, Example City"])
        self.assertEqual(self.writes, [])


class AccountSetup(Synthetic):
    """Quinn's setup tools: the read, the preview that sends nothing, then exactly one approved write."""

    agent = "quinn"

    def check(self, tool, read, change, sent, *, name):
        got, is_error = self.call(tool, **read)
        self.assertFalse(is_error, got)
        self.assertIn(name, json.dumps(got))
        preview, is_error = self.call(tool, **change)
        self.assertFalse(is_error, preview)
        self.assertIs(preview["result"]["commit"], False)
        self.assertEqual(self.writes, [], "a preview sent something")
        shown = preview["result"]
        self.assertEqual((shown["method"], shown["path"].removeprefix(client.BASE_URLS["map"]), shown["body"]), sent)
        code = {"confirm": preview["result"]["confirm_code"]} if "confirm_code" in preview["result"] else {}
        done, is_error = self.call(tool, **change, commit=True, **code)
        self.assertFalse(is_error, done)
        self.assertEqual(self.writes, [sent])

    def test_siftline(self):
        self.api.update({"/siftline/board/": rows(BOARDS),
                         f"/siftline/board/{uid(1)}/": {"columns": [{"uuid": uid(3), "title": "New Lead"}]},
                         f"/siftline/board/{uid(1)}/column/": rows([{"uuid": uid(3), "title": "New Lead"}])})
        self.check("siftline", {"action": "columns", "board": "Lead Management"},
                   {"action": "rename-column", "board": "Lead Management", "column": "New Lead", "new_title": "Fresh"},
                   ("PATCH", f"/api/internal/siftline/board/{uid(1)}/column/{uid(3)}/", {"title": "Fresh"}),
                   name="New Lead")

    def test_custom_fields(self):
        self.api.update({"/custom-fields/group/": rows([{"id": 7, "uuid": uid(7), "label": "Condition"}]),
                         "/custom-fields/": rows([])})
        self.check("custom_fields", {"action": "groups"},
                   {"action": "create-field", "label": "Roof", "field_type": "select", "group": "Condition",
                    "options": ["Good", "Replace"]},
                   ("POST", "/api/internal/custom-fields/", {
                       "entity_type": "property", "label": "Roof", "field_type": "select", "required": False,
                       "is_active": True, "group_id": 7, "options": [{"label": "Good"}, {"label": "Replace"}]}),
                   name="Condition")

    def test_task_presets(self):
        self.api.update({"/task-group/": rows([{"uuid": uid(4), "title": "Leads"}]),
                         f"/task-group/{uid(4)}/task-preset/": rows([{"uuid": uid(5), "title": "Call New Lead"}])})
        self.check("task_presets", {"action": "presets", "group": "Leads"},
                   {"action": "create-preset", "title": "Warm Follow Up", "group": "Leads"},
                   ("POST", "/api/internal/task-preset/",
                    {"title": "Warm Follow Up", "task_group_uuid": uid(4), "order": 1}), name="Call New Lead")

    def test_account_statuses(self):
        self.api["/custom-status/"] = rows([{"uuid": uid(6), "title": "Ghosting", "is_active": True}])
        self.check("account_statuses", {"action": "statuses"}, {"action": "turn-off", "status": "Ghosting"},
                   ("PATCH", f"/api/internal/custom-status/{uid(6)}/", {"is_active": False}), name="Ghosting")

    def test_siftmap_filter_presets(self):
        self.map["/filters/"] = rows([{"id": 8, "name": "Tired Landlords"}])
        got, _ = self.call("siftmap_filter_presets", action="create", name="Vacant", filters={"type_single_family": True})
        body = got["result"]["body"]
        self.assertEqual((body["name"], body["filter_data"]["filters"]), ("Vacant", {"type_single_family": True}))
        self.check("siftmap_filter_presets", {"action": "list"},
                   {"action": "create", "name": "Vacant", "filters": {"type_single_family": True}},
                   ("POST", "/filters/", body), name="Tired Landlords")
        # Auto-add spends usage on its own, so it can't be saved without a stop.
        got, is_error = self.call("siftmap_filter_presets", action="create", name="V", auto_add=True,
                                  filters={"type_single_family": True})
        self.assertTrue(is_error)
        self.assertIn("limit", got["error"])


class MarketOverlays(Synthetic):
    agent = "atlas"
    COUNTY = {"county": "Citrus", "state": "FL", "property_type": "single family"}

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(market_packet, "load_packet", return_value={
            "farm": {"farm": [{"zip": "34450"}, {"zip": "34452"}]}}))

    def test_closed_deals_land_on_the_farm_and_an_unmatched_one_is_named(self):
        homes = {"1": "1 Oak St, Inverness, FL 34450", "2": "2 Elm St, Ocala, FL 34470"}
        self.map["/properties/search-autocomplete/"] = lambda body, _: rows(
            [{"dataflik_id": k} for k, v in homes.items() if v.split(",")[0] in body["search"]])
        self.map["/properties/search/"] = lambda body, _: {"total_results": 1, "results": [
            {"id": int(a["search"]), "address": homes[a["search"]], "estimatedValue": 200000} for a in body["addresses"]]}
        result, is_error = self.call("closed_deal_overlay", **self.COUNTY,
                                     addresses="\n".join([*homes.values(), "9 Nowhere Rd, Inverness, FL 34450"]))
        self.assertFalse(is_error, result)
        self.assertEqual((result["closings"], result["matched"], result["farm_share"]), (3, 2, "50.0%"))
        self.assertEqual((result["keep_closing"], result["closings_outside_farm"]), (["34450"], ["34470"]))
        self.assertEqual(result["farm_zips_with_no_closings"], ["34452"])
        self.assertEqual(result["unmatched"], ["9 Nowhere Rd, Inverness, FL 34450"])
        self.assertTrue(result["sample_thin"])
        self.assertEqual(self.writes, [])
        empty, is_error = self.call("closed_deal_overlay", **self.COUNTY, addresses="")
        self.assertTrue(is_error)
        self.assertIn("Do not invent", empty["error"])

    def test_leads_overlay_counts_a_sold_lead_as_lost(self):
        with patch.object(client.Account, "sold_table", return_value={"rows": [{"property_address": "2 Elm St"}]}):
            result, is_error = self.call("leads_overlay", **self.COUNTY,
                                         addresses="1 Oak St, Inverness, FL 34450\n2 Elm St, Ocala, FL 34470")
        self.assertFalse(is_error, result)
        self.assertEqual((result["lead_count"], result["sold_or_lost"]), (2, 1))
        self.assertEqual({r["zip"]: r["in_farm"] for r in result["by_zip"]}, {"34450": True, "34470": False})
        self.assertEqual(result["lost_deals"], [{"address": "2 Elm St, Ocala, FL 34470", "zip": "34470"}])

    def test_doors_to_deal_ranks_by_doors_per_sale_and_refuses_wrong_sales(self):
        sale = {"fips": "12017", "property_type_group": "single_family_residence", "is_investor_sale": True,
                "property_zip": "34450", "neighborhood": None}
        sales = [{**sale, "dataflik_id": n, "sale_date": "2026-05-01", "is_in_my_records": n == 1,
                  "distressor_data": {("is_vacant_property" if n <= 6 else "is_absentee_owners"): {"is_active": True}}}
                 for n in range(1, 13)]
        finder = "/market-finder"
        self.api.update({
            f"{finder}/counties/": {"items": [{"name": "Citrus", "code": "12017", "state": "FL"}]},
            f"{finder}/back-testing/filters/": {"dates": ["2026-05-01"]},
            f"{finder}/back-testing/properties/": {"items": sales, "total": len(sales)},
        })
        self.map["/properties/search/"] = lambda body, _: {
            "total_results": 60 if "vacant" in body["filters"]["distressors_include"] else 600, "results": []}
        result, is_error = self.call("doors_to_deal", county="Citrus", state="FL")
        self.assertFalse(is_error, result)
        self.assertEqual((result["investor_sales"], result["already_in_your_account"]), (12, 1))
        self.assertEqual([(r["combination"], r["doors_per_deal"]) for r in result["combinations"]],
                         [("Vacant", 10.0), ("Absentee", 100.0)])
        self.assertEqual(self.writes, [])
        sales[0]["fips"] = "99999"  # the filter was ignored, so nothing may be counted
        result, is_error = self.call("doors_to_deal", county="Citrus", state="FL")
        self.assertTrue(is_error)
        self.assertNotIn("combinations", result)


HOME = "10 Sample Ln, Raleigh, NC 27601"


class PropertyNumbers(Synthetic):
    agent = "roma"

    def setUp(self):
        super().setUp()
        self.paid: list[int] = []
        place = {"street": "10 Sample Ln", "city": "Raleigh", "state": "NC", "postal_code": "27601",
                 "county": "Wake", "latitude": 35.78, "longitude": -78.64}
        self.record = {"uuid": uid(70), "dataflik_id": 100, "address": place, "living_square_feet": 1500}
        self.api.update({
            "/property/autocomplete/": lambda _, params: rows([self.record]),
            f"/property/{uid(70)}/": self.record,
            f"/property/{uid(70)}/message/": rows([]), f"/property/{uid(70)}/custom-field/": rows([]),
        })
        self.found = {"id": 100, "address": HOME, "county": "Wake", "squareFeet": 1500, "estimatedValue": 290000}
        self.map["/properties/search-autocomplete/"] = rows([{"dataflik_id": 100}])
        self.map["/properties/search/"] = self.search
        self.details = {100: self.house(100, [])}
        for n in range(101, 109):
            self.details[n] = self.house(n, [
                {"sale_date": ago(200), "sale_price": 150000, "seller_name": "PAT DOE", "buyer_name": "SAMPLE HOMES LLC"},
                {"sale_date": ago(40), "sale_price": 300000, "seller_name": "SAMPLE HOMES LLC", "buyer_name": "LEE ROE"}])

        def opened(acct, property_id, *, commit=False):
            number = int(property_id)
            if commit:
                self.paid.append(number)
            return {"commit": commit, "detail": self.details[number]}

        self.enterContext(patch.object(client.Account, "map_detail", opened))

    def house(self, n, sales):
        at = f"-78.64{n % 10} 35.78{n % 10}"
        return {"id": n, "living_square_feet": 1500, "bedrooms": 3, "bathrooms": 2, "years_built": 1980,
                "property_type": "Single Family", "state": "NC", "zip": "27601", "sale_history": sales,
                "neighborhood": {"name": "Oakwood"}, "last_sale_date": sales[-1]["sale_date"] if sales else None,
                "last_sale_price": sales[-1]["sale_price"] if sales else None,
                "parcel_boundary": f"POLYGON(({at}, {at}, {at}, {at}))"}

    def search(self, body, _):
        if any(a.get("type") == "ids" for a in body.get("addresses") or []):
            return {"total_results": 1, "results": [self.found]}
        size, first = body["size"], body["result_index"] - 1
        comps = [{"id": n, "address": f"{n} Sample Ln, Raleigh, NC 27601", "squareFeet": 1500, "estimatedValue": 295000,
                  "latitude": 35.781, "longitude": -78.641} for n in range(101, 109)]
        return {"total_results": len(comps), "results": comps[first:first + size]}

    def test_comps_price_the_flip_resales_and_the_investor_buys(self):
        result, is_error = self.call("real_estate_comping", address=HOME, commit_map=True)
        self.assertFalse(is_error, result)
        found = result["findings"]
        self.assertEqual((found["arv"]["count"], found["arv"]["median_ppsf"], found["arv"]["anchor_value"]), (8, 200.0, 300000.0))
        self.assertEqual((found["wholesale"]["count"], found["wholesale"]["anchor_value"]), (8, 150000.0))
        self.assertEqual(found["subject"]["gla"], 1500.0)
        self.assertEqual(sorted(self.paid), list(range(100, 109)), "each home is opened once")
        self.assertFalse(result["posted_to_message_board"])
        self.assertEqual(self.writes, [])

    def test_comps_stop_at_a_preview_when_opening_costs_usage(self):
        self.api["/property/autocomplete/"] = rows([])
        result, is_error = self.call("real_estate_comping", address=HOME)
        self.assertTrue(is_error)
        self.assertEqual(result["error"], "map_detail_needs_commit")
        self.assertEqual(self.paid, [])

    def test_rehab_with_nothing_known_recommends_medium_and_adds_no_system_dollars(self):
        result, is_error = self.call("rehab_estimator", address=HOME)
        self.assertFalse(is_error, result)
        found = result["findings"]
        self.assertEqual((found["recommended"], found["recommended_base"], found["recommended_buffered"]),
                         ("medium", 37500, 41250))
        self.assertEqual(set(found["capex"].values()), {"unknown"})
        self.assertEqual(found["interior_plus_capex_add_on"], found["recommended_buffered"])
        self.assertEqual((self.paid, self.writes), ([], []))

    def test_rehab_stops_at_a_preview_when_the_size_costs_usage(self):
        self.api["/property/autocomplete/"] = rows([])
        del self.found["squareFeet"]
        result, is_error = self.call("rehab_estimator", address=HOME)
        self.assertTrue(is_error)
        self.assertEqual(result["error"], "map_detail_needs_commit")
        self.assertEqual(self.paid, [])


if __name__ == "__main__":
    unittest.main()
