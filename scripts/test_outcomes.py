"""Offline checks that each requested outcome keeps its own evidence. Synthetic places and rows only."""
from __future__ import annotations

import json
import os
import random
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
with patch("dotenv.load_dotenv", return_value=False):
    from app import bus, calculations, config, datasets, dispatcher, evidence, jobs, objectives, outcomes, skills
    from app import origin, rate_queue, rooms, runner, state
    from app import work as lifecycle
    from clients.throttle import RateBudget
import starter_team  # noqa: E402
import test_objectives as example  # noqa: E402
import test_shared_work as shared  # noqa: E402
from test_shared_work import response, use  # noqa: E402

WHEN = "2026-11-20T15:00:00+00:00"
MONTHS = [f"2026-{m:02d}-01" for m in range(5, 11)]
COMBOS = "Show me the most common list combinations on my records in Wake County, NC."
OVERLAP = "Find which sold properties in Wake County, NC over the last 6 months are in my records."
FOLLOW = OVERLAP + " Mark them as sold and send those to Roma to audit."
FULL = (COMBOS + " " + FOLLOW + " Then build a buy box for single family in Wake County, NC and send it to Quinn "
        "to create a SiftMap filter.")


def setUpModule():
    starter_team.use()


def record(n, lists=(), system=(), county="Wake", state="NC"):
    return {"record": f"r{n}", "address": f"{n} Fixture Rd", "zip": "27601", "county": county, "state": state,
            "lists": list(lists), "system_lists": list(system)}


def records(rows, filters=None, ident="records-1", **extra):
    return {"id": ident, "source": "records", "scope": {"filters": filters or {"list_count": [0, None]}},
            "rows": rows, "issues": [], "coverage": {"fetched": len(rows), "details": len(rows)}, "as_of": WHEN, **extra}


def sale(n, mine=False, **extra):
    return {"sale": f"s{n}", "property_id": 100 + n, "address": f"{n} Sample Ln", "zip": "27601", "county": "Wake",
            "state": "NC", "sale_date": "2026-09-01", "sale_amount": 200000 + n, "beds": 3, "year_built": 1980,
            "property_type_group": "single_family_residence", "distressors": ["Vacant"], "is_in_my_records": mine,
            **extra}


def sales(rows, filters=None, ident="sold-1", total=None, **scope):
    total = len(rows) if total is None else total
    return {"id": ident, "source": "sold-properties", "rows": rows, "issues": [], "as_of": WHEN,
            "scope": {"county": "Wake", "state": "NC", "months": MONTHS, "last_months": 6,
                      "filters": filters or {}, "sales": total, **scope},
            "coverage": {"fetched": len(rows), "total": total}}


def mapped(n=3, county="Wake"):
    return {"id": "siftmap-1", "source": "siftmap", "issues": [], "as_of": WHEN, "coverage": {"fetched": n},
            "scope": {"query": {"county": county, "state": "NC"},
                      "applied": {"addresses": [{"type": "county", "search": county, "state": "NC"}],
                                  "filters": {"extra_owner_absentee": True}}},
            "rows": [{"property_id": str(i), "address": f"{i} Map Ct", "county": county, "state": "NC",
                      "mlsSold": True, "lastSaleDate": "2026-09-01"} for i in range(n)]}


def box(county="Wake", state="NC", kind="sfr", **extra):
    return {"ok": True, "county": {"name": county, "state": state}, "property_types": [kind],
            "window": "Sold Properties 2026-05 to 2026-10", "investor_sales": 420, "unique_buyers": 90,
            "avatar": {"year_built": {"low": 1960, "high": 2005}, "value_band": {"low": 150000, "high": 300000},
                       "zips": ["27601", "27603"], "zip_source": "farm"},
            "buckets": [{"layers": ["Vacant"], "records": 50}],
            "siftmap_search": {"county": county, "state": state, "zips": ["27601", "27603"],
                               "property_types": ["single family"]}, **extra}


def found(facts, tool="buy_box", **extra):
    return {"kind": "skill_job", "agent": "atlas", "tool": tool, "source": "buy box", "ok": True, "facts": facts,
            "as_of": WHEN, **extra}


def work(text, *tables, findings=(), owner="atlas"):
    goal = objectives.contract(text)
    assert goal.get("outcomes"), text
    return objectives.Assignment({"text": text, "objective": goal, "owner": owner, "datasets": list(tables),
                                  "findings": {str(i): f for i, f in enumerate(findings)}})


def mine(*rows, **filters):
    return sales(list(rows), {"in_my_records": True, **filters}, ident="slice")


def sent(assignment, request, facts="", *, to="roma", status="done", tool="analysis", inputs=None, bind=True):
    """A delegated job as the runtime creates it and reports it back."""
    args = {"teammate": to, "request": request, "inputs": inputs or {}, "expected": "Findings.", "tool": tool}
    job = jobs.analysis(to, request, args["inputs"], args["expected"])
    if bind:
        assignment.bind_transfer(job, args)
        if "bound" not in job["payload"]:
            # Analysis is refused for an audit now. Work bound before that refusal still proves nothing.
            bound = outcomes.transfer(assignment, to, args={"request": request})[1]
            if bound:
                job["payload"].update(bound=bound, text=bound["instruction"], expected=bound["expected"])
    return lifecycle._finding({**job, "status": status, "result": {"text": facts, "turns": 1}, "finished_at": WHEN})


def audited(assignment, request, report="", read=("1 Sample Ln",), *, to="roma", status="done", action="record-notes",
            data=None, calls=(), tables=(), payload=None):
    """A delegated investigation that read `read` live and reported `report`."""
    args = {"teammate": to, "request": request, "inputs": {}, "expected": "Findings.", "tool": "read_objective"}
    job = jobs.investigation(to, request, {}, args["expected"])
    assignment.bind_transfer(job, args)
    data = [{"text": "No callback."}] if data is None else data
    reads = {}
    for i, (act, target, got) in enumerate([(action, {"record": r}, data) for r in read] + list(calls)):
        reads[str(i)] = lifecycle._finding({
            "task_type": "skill_job", "target_agent": to, "status": "done",
            "payload": {"tool": "datasift_account", "delegated": True, "args": {"action": act, "args": target}},
            "result": {"evidence": {"ok": True, "facts": {"ok": True, "result": got}}}})
    if isinstance(report, list):
        report = json.dumps({"results": report})
    child = objectives.Assignment({**job["payload"], "kind": "read_objective", "findings": reads,
                                   "datasets": list(tables), **(payload or {})})
    answer, proof, _ = child.finish(report, child.gaps())
    return lifecycle._finding({**job, "payload": {**job["payload"], "objective": child.goal}, "status": status,
                               "result": {"text": answer, "reply": answer, "evidence": proof, "turns": 1},
                               "finished_at": WHEN})


def finish(assignment, text="All done. I updated the statuses and sent everything over."):
    answer, proof, files = assignment.finish(text, assignment.gaps())
    return answer, {o["id"]: o for o in proof["facts"]["outcomes"]}, proof, files


class Recognition(unittest.TestCase):
    def kinds(self, text):
        return [o["id"] for o in objectives.contract(text).get("outcomes", [])]

    def test_each_part_is_its_own_outcome(self):
        goal = objectives.contract(FULL)
        by = {o["id"]: o for o in goal["outcomes"]}
        self.assertEqual(set(by), {"combinations", "overlap", "status", "handoff:roma", "buy_box", "filter:quinn"})
        self.assertEqual(goal["required_data"], ["records", "sold-properties"])
        self.assertEqual((by["combinations"]["county"], by["combinations"]["state"]), ("wake", "NC"))
        self.assertEqual(by["overlap"]["last_months"], 6)
        self.assertNotIn("last_months", by["buy_box"])
        self.assertEqual(by["buy_box"]["property_types"], ["sfr"])
        self.assertEqual((by["status"]["target"], by["handoff:roma"]["depends_on"]), ("sold", "overlap"))
        self.assertEqual(by["filter:quinn"]["depends_on"], "buy_box")

    def test_other_wordings(self):
        for text in ("Check the overlap between my records and sold properties in Wake County NC",
                     "How many of my records show up in Sold Properties for Wake County, NC?",
                     "Cross-check my records against sold properties in Wake County NC",
                     "Pull sold properties for Wake County NC that are already inside our CRM"):
            self.assertEqual(self.kinds(text), ["overlap"], text)
            self.assertEqual(objectives.contract(text)["county"], "wake", text)
        for text in ("Find the top combinations of lists in our account",
                     "Find the record combinations in my records page for St. Johns County, FL"):
            self.assertEqual(self.kinds(text), ["combinations"], text)
        self.assertEqual(objectives.contract(text)["county"], "st. johns")
        goal = objectives.contract(OVERLAP + " Change their status to Dead Lead.")
        self.assertEqual(goal["outcomes"][-1]["target"], "Dead Lead")

    def test_unrelated_and_declined_requests_stay_out(self):
        for text in (example.DUVAL, "What is the most prominent list combination in sold properties?",
                     "In Sold Properties for Wake County, NC, what's the average sale price by ZIP?",
                     "Build a buy box for Wake County NC", "Don't check which sold properties are in my records",
                     "How would you find list combinations on my records?",
                     "Which list combinations on my records did you find earlier?",
                     "> " + OVERLAP + "\nTell me what this means"):
            self.assertEqual(self.kinds(text), [], text)
        self.assertEqual(self.kinds(OVERLAP + " Don't mark them as sold."), ["overlap"])
        self.assertNotIn("outcomes", objectives.contract(FULL, private=True))

    def test_building_a_filter_is_not_a_search(self):
        for text in ("Find all the vacant properties and create a filter inside of SiftMap",
                     "Get every result and build a new SiftMap filter for me",
                     "Check which homes sell and set up a saved filter in siftmap for all of them"):
            self.assertNotIn("siftmap", objectives.contract(text)["required_data"], text)
        both = "Search SiftMap for absentee homes in Wake County NC and then create a SiftMap filter for them"
        self.assertEqual(objectives.contract(both.replace("for absentee", "for all absentee"))["required_data"],
                         ["siftmap"])
        self.assertEqual(self.kinds(COMBOS + " " + both), ["combinations", "map_search", "filter"])

    def test_corrections_and_clarifications_reach_each_outcome(self):
        goal = objectives.contract(FULL + "\nCorrection: use Durham County instead")
        self.assertEqual({o["county"] for o in goal["outcomes"] if "county" in o}, {"durham"})
        text = "Find which sold properties in Wake County are in my records"
        a = work(text)
        answer, _, _, _ = finish(a, "Which state is Wake County in?")
        self.assertIn("Which state is Wake County in?", answer)
        resumed = objectives.answer_input(a.goal, "North Carolina")
        self.assertEqual(resumed["outcomes"][0]["state"], "NC")


class Combinations(unittest.TestCase):
    def test_exact_sets_ignore_order_and_repeats(self):
        rows = [record(1, ["Probate", "Vacant"]), record(2, ["Vacant", "probate", "Vacant"]),
                record(3, ["Vacant"], ["Probate"]), record(4, ["Vacant"]), record(5), record(1, ["Probate", "Vacant"])]
        facts, combos = calculations.list_combinations(records(rows), county="wake", state="NC")
        self.assertEqual([(c["combination"], c["records"]) for c in combos], [("Probate + Vacant", 3), ("Vacant", 1)])
        self.assertEqual((facts["in_scope"], facts["duplicates"], facts["unlisted"]), (5, 1, 1))

    def test_county_count_is_kept_apart_from_the_account_total(self):
        rows = [record(1, ["A", "B"]), record(2, ["B", "A"], county="Wake County", state="North Carolina"),
                record(3, ["Elsewhere"], county="Durham"), record(4, ["Elsewhere"], state="TX")]
        answer, got, proof, _ = finish(work(COMBOS, records(rows)))
        self.assertTrue(proof["ok"])
        self.assertIn("2 distinct records in Wake County, NC, out of 4 across the whole account.", answer)
        self.assertIn("A + B: 2", answer)
        self.assertNotIn("Elsewhere", answer)
        self.assertEqual(got["combinations"]["evidence"]["outside"], 2)

    def test_a_narrowed_read_is_not_called_the_whole_account(self):
        rows = [record(1, ["A"])]
        answer, got, _, _ = finish(work(COMBOS, records(rows, {"any_county": ["Wake"]})))
        self.assertIn("1 distinct record in Wake County, NC.", answer)
        self.assertNotIn("whole account", answer)
        answer, got, _, _ = finish(work(COMBOS, records(rows, {"any_county": ["Wake"], "bedrooms": [3, None]})))
        self.assertIn("Limited to bedrooms: 3, any.", answer)
        answer, _, _, _ = finish(work("Show me the list combinations on my records", records(rows)))
        self.assertIn("1 distinct record across the whole account.", answer)

    def test_gaps_and_ambiguity_are_visible(self):
        a = work(COMBOS, records([record(1, ["A"]), record(2, ["A"], county="")]))
        answer, got, proof, _ = finish(a)
        self.assertEqual((got["combinations"]["status"], a.goal["status"], proof["ok"]), ("partial", "partial", False))
        self.assertIn("Left out 1 record with no county or state.", answer)
        bare = records([{"record": "r1", "county": "Wake", "state": "NC", "list_count": 2}])
        self.assertTrue(work(COMBOS, bare).gaps())
        _, got, _, _ = finish(work(COMBOS, records([record(1, ["A"])], issues=["missing page"])))
        self.assertEqual(got["combinations"]["status"], "blocked")
        a = work("Show me the list combinations on my records in Wake County",
                 records([record(1, ["A"]), record(2, ["A"], state="TX")]))
        answer, _, _, _ = finish(a)
        self.assertIn("Which state do you mean?", answer)
        self.assertEqual(a.goal["awaiting"], "state")

    def test_a_read_of_another_county_is_not_this_county(self):
        answer, got, _, _ = finish(work(COMBOS, records([], {"any_county": ["Durham"]})))
        self.assertEqual(got["combinations"]["status"], "unknown")
        self.assertIn("any county: Durham", answer)
        answer, _, _, _ = finish(work("Show me the list combinations on my records",
                                      records([record(1, ["A"])], {"any_county": ["Wake"]})))
        self.assertIn("Limited to any county: Wake.", answer)
        _, got, _, _ = finish(work(COMBOS, records([record(1, ["A"], county="")], {"any_county": ["Wake"]})))
        self.assertEqual((got["combinations"]["status"], got["combinations"]["evidence"]["in_scope"]), ("done", 1))

    def test_list_ids_become_names(self):
        ident = example.ident(7)
        table = records([record(1, [ident, "Vacant"])])
        a = work(COMBOS, table)
        self.assertIn("catalogs", a.gaps()[0])
        answer, _, _, _ = finish(a)
        self.assertNotIn(ident, answer)
        catalog = {"id": "lists-1", "source": "lists", "scope": {}, "issues": [], "as_of": WHEN,
                   "rows": [{"uuid": ident, "title": "Probate"}]}
        answer, got, _, _ = finish(work(COMBOS, table, catalog))
        self.assertIn("Probate + Vacant: 1", answer)
        self.assertEqual(got["combinations"]["status"], "done")


class Overlap(unittest.TestCase):
    def test_zero_overlap_beside_market_sales(self):
        market = sales([sale(i) for i in range(40)], ident="sold-all")
        for tables in ((market,), (sales([], {"in_my_records": True}), market)):
            a = work(FOLLOW, *tables)
            answer, got, proof, files = finish(a)
            self.assertIn("0 of 40 investor sales are in your records.", answer)
            self.assertIn("Window: May 2026 through Oct 2026 (6 months).", answer)
            self.assertIn("Coverage: complete", answer)
            self.assertEqual([got[k]["status"] for k in ("overlap", "status", "handoff:roma")],
                             ["done", "not needed", "not needed"])
            self.assertIn("No matching rows to update.", answer)
            self.assertIn("No matching rows for Roma to audit.", answer)
            self.assertEqual((a.goal["status"], proof["ok"], files), ("verified", True, []))
        answer, _, _, _ = finish(work(OVERLAP, sales([], {"in_my_records": True})))
        self.assertIn("0 investor sales are in your records. Window", answer)
        self.assertIn("Filters: in my records: yes.", answer)

    def test_matches_leave_actions_open_without_evidence(self):
        a = work(FOLLOW, sales([sale(1, True), sale(2), sale(3, True)]))
        answer, got, proof, files = finish(a)
        self.assertIn("2 of 3 investor sales are in your records.", answer)
        self.assertEqual((got["status"]["status"], got["handoff:roma"]["status"]), ("blocked", "pending"))
        self.assertIn("No installed skill can change a record's status", answer)
        self.assertNotIn("updated the statuses", answer)
        self.assertIn("Still open: Status update to Sold; Roma audit.", answer)
        self.assertEqual((a.goal["status"], proof["ok"]), ("partial", False))
        self.assertEqual(files[0]["name"], "sold-overlap.csv")
        self.assertEqual(len(files[0]["content"].strip().splitlines()), 3)

    def test_actions_complete_only_with_evidence(self):
        # A teammate's name and a bare count used to be enough. Both now have to name the matched record.
        table = sales([sale(1, True)], {"in_my_records": True})
        roma = audited(work(FOLLOW, table), "Audit 1 Sample Ln", "1 Sample Ln: no follow-up task was set.")
        _, got, _, _ = finish(work(FOLLOW, table, findings=[roma]))
        self.assertEqual(got["handoff:roma"]["status"], "done")
        _, got, _, _ = finish(work(FOLLOW, table, findings=[{**roma, "ok": False, "proofs": []}]))
        self.assertEqual(got["handoff:roma"]["status"], "blocked")
        tool = skills.Tool("datasift_account", "datasift-account", {}, None)
        call = {"action": "set-status", "args": {"records": "1 Sample Ln", "status": "Sold"}}
        for commit, want in ((False, "blocked"), (True, "done")):
            a = work(FOLLOW, table)
            a.record(tool, call, json.dumps({"ok": True, "result": {"commit": commit}}), False)
            self.assertEqual(finish(a)[1]["status"]["status"], want)

    def test_missing_or_partial_data_is_unknown(self):
        broken = sales([], {"in_my_records": True})
        broken["issues"] = ["missing page"]
        unflagged = sale(2)
        del unflagged["is_in_my_records"]
        failed = {"kind": "dataset_read", "agent": "atlas", "source": "sold-properties", "ok": False,
                  "error": "Sold Properties stopped at 500 of 900 sales."}
        cases = [work(FOLLOW), work(FOLLOW, findings=[failed]), work(FOLLOW, broken),
                 work(FOLLOW, sales([sale(1, True)], total=9)), work(FOLLOW, sales([sale(1, True), unflagged])),
                 work(FOLLOW, sales([sale(1, False)], {"in_my_records": True})),
                 work(FOLLOW, sales([], {"in_my_records": True}, county="Durham")),
                 work(FOLLOW, sales([], {"in_my_records": True}, months=MONTHS[-3:], last_months=3)),
                 work(FOLLOW, sales([], {"in_my_records": True, "property_types": "sfr"}))]
        for a in cases:
            answer, got, proof, files = finish(a, "Nothing overlapped.")
            self.assertEqual([got[k]["status"] for k in ("overlap", "status", "handoff:roma")],
                             ["unknown", "blocked", "blocked"], answer)
            self.assertNotIn("Nothing overlapped", answer)
            self.assertEqual((a.goal["status"], proof["ok"], files), ("blocked", False, []))
        answer = finish(work(FOLLOW, sales([sale(1, True)], total=9)))[0]
        self.assertIn("Coverage: incomplete, 1 of 9 rows read.", answer)
        self.assertIn("stopped at 500 of 900", finish(work(FOLLOW, findings=[failed]))[0])

    def test_map_and_last_sale_rows_never_stand_in(self):
        rows = [{**record(1, ["A"]), "last_sold": "2026-09-01", "mls_status": "Sold"}]
        a = work(FOLLOW, mapped(), records(rows))
        a.calculate({"dataset": "siftmap"})
        answer, got, _, files = finish(a, "3 of your properties sold.")
        self.assertEqual(got["overlap"]["status"], "unknown")
        self.assertIn("don't count as verified overlap", answer)
        self.assertFalse(files)
        with self.assertRaises(ValueError):
            calculations.sold_overlap(mapped())

    def test_requested_filters_have_to_be_applied(self):
        text = "Find which single family sold properties in Wake County NC are in my records"
        _, got, _, _ = finish(work(text, sales([], {"in_my_records": True})))
        self.assertEqual(got["overlap"]["status"], "unknown")
        _, got, _, _ = finish(work(text, sales([], {"in_my_records": True, "property_types": "sfr"})))
        self.assertEqual(got["overlap"]["status"], "done")
        text = "Find which sold properties in ZIP 27601 in Wake County NC are in my records. Mark them as sold."
        _, got, _, _ = finish(work(text, sales([], {"in_my_records": True})))
        # An unfiltered read used to pass as partial. It describes a different set of sales, so it is unknown.
        self.assertEqual((got["overlap"]["status"], got["status"]["status"]), ("unknown", "blocked"))

    def test_full_history_must_be_the_full_history(self):
        text = "Find which sold properties in Wake County NC are in my records for as many months back as you can. " \
               "Mark them as sold."
        a = work(text, sales([], {"in_my_records": True}))
        _, got, _, _ = finish(a)
        self.assertEqual((got["overlap"]["status"], got["status"]["status"]), ("partial", "pending"))
        _, got, _, _ = finish(work(text, sales([], {"in_my_records": True}, all_months=True)))
        self.assertEqual((got["overlap"]["status"], got["status"]["status"]), ("done", "not needed"))

    def test_all_months_reads_every_available_month(self):
        from app.registry import load_agents
        agent = load_agents()["atlas"]
        lib, fixture = example.library(agent), example.AccountFixture()
        fixture.extra["/back-testing/properties/"] = lambda path, params: {"items": [], "total": 0}
        with patch.object(lib.Account, "request", side_effect=fixture.request):
            job = datasets.branch(agent, {"source": "sold-properties", "args": {
                "county": "Duval", "state": "FL", "months": "all", "filters": {"in_my_records": True}}}, "Read.")
            proof, table = datasets.read(agent, job["payload"])
        self.assertTrue(proof["ok"], proof)
        self.assertEqual(table["scope"]["months"], fixture.dates)
        self.assertTrue(table["scope"]["all_months"])
        self.assertEqual(calculations.sold_overlap(table)[0]["overlap"], 0)


class BuyBox(unittest.TestCase):
    ASK = OVERLAP + " Then build a buy box for single family."

    def status(self, *tables, findings=(), text=ASK):
        return finish(work(text, sales([], {"in_my_records": True}), *tables, findings=findings))

    def test_a_matching_result_stands_on_its_own(self):
        answer, got, proof, _ = self.status(findings=[found(box())])
        self.assertTrue(proof["ok"])
        self.assertEqual(got["buy_box"]["evidence"]["investor_sales"], 420)
        self.assertIn("from 420 investor sales, Sold Properties 2026-05 to 2026-10.", answer)
        self.assertIn("Result returned 2026-11-20.", answer)
        inner = {k: v for k, v in box().items() if k not in ("county", "property_types", "ok")}
        whole = {"ok": True, "county": {"name": "Wake", "state": "NC"}, "property_types": ["sfr"],
                 "window": "last 12 months", "buy_box": inner}
        self.assertEqual(self.status(findings=[found(whole, "market_analysis")])[1]["buy_box"]["status"], "done")

    def test_mismatched_or_undated_results_do_not_count(self):
        one_zip = box()
        one_zip["avatar"] = {**one_zip["avatar"], "zips": ["27601"], "zip_source": "asked"}
        for finding in (found(box("Durham")), found(box(state="VA")), found(box(kind="condo")), found(one_zip),
                        found(box(), as_of=""), found(box(window="")), found({"ok": True, "count": 3}),
                        found(box(), tool="farm_rank")):
            _, got, proof, _ = self.status(findings=[finding])
            self.assertEqual(got["buy_box"]["status"], "pending", finding)
            self.assertFalse(proof["ok"])

    def test_only_countywide_sales_can_profile_a_buy_box(self):
        rows = [sale(i, True) for i in range(4)]
        sliced = sales(rows, {"in_my_records": True})
        answer, got, _, _ = finish(work(self.ASK, sliced))
        self.assertEqual(got["buy_box"]["status"], "pending")
        self.assertIn("too narrow", answer)
        self.assertEqual(calculations.sold_profile([sliced], "buy box"), "")
        narrow = sales(rows, {"property_types": "sfr", "zips": ["27601"]}, ident="sold-2")
        self.assertEqual(self.status(narrow)[1]["buy_box"]["status"], "pending")
        whole = sales(rows, {"property_types": "single family"}, ident="sold-3")
        answer, got, proof, _ = self.status(whole)
        # This used to expect "done". A profile only describes sales: it has no search criteria that a
        # filter or a teammate could act on, so counting it as a buy box released Quinn with nothing usable.
        self.assertEqual(got["buy_box"]["status"], "partial")
        self.assertFalse(proof["ok"])
        self.assertIn("Profile of 4 countywide investor sales", answer)

    def test_missing_type_and_failures_stay_visible(self):
        waiting = found({"ok": False, "needs_type": True}, ok=False, error="Ask once: single family only?")
        a = work(OVERLAP + " Build a buy box.", sales([], {"in_my_records": True}), findings=[waiting])
        answer, got, _, _ = finish(a, "Should I use single family only?")
        self.assertIn("Waiting on your choice of property type.", answer)
        self.assertTrue(answer.endswith("Should I use single family only?"))
        _, got, _, _ = self.status(findings=[found({}, ok=False, error="DataSift timed out.")])
        self.assertEqual(got["buy_box"]["status"], "blocked")


class Together(unittest.TestCase):
    def test_a_later_calculation_keeps_every_outcome(self):
        a = work(FULL, records([record(1, ["Probate", "Vacant"])]), sales([], {"in_my_records": True}), mapped())
        a.calculate({"dataset": "records", "group_by": "lists"})
        a.calculate({"dataset": "siftmap"})
        answer, got, _, files = finish(a)
        self.assertEqual({k: o["status"] for k, o in got.items()}, {
            "combinations": "done", "overlap": "done", "buy_box": "pending", "status": "not needed",
            "handoff:roma": "not needed", "filter:quinn": "blocked"})
        self.assertIn("Probate + Vacant: 1", answer)
        self.assertNotIn("SiftMap properties", answer)
        self.assertEqual((a.goal["status"], files), ("partial", []))

    def test_search_and_filter_are_both_tracked(self):
        text = COMBOS + " Search SiftMap for every absentee home in Wake County, NC and have Quinn create a SiftMap filter."
        a = work(text, records([record(1, ["A"])]))
        self.assertEqual(a.gaps(), ["complete siftmap data for Wake County, NC"])
        a = work(text, records([record(1, ["A"])]), mapped(county="Durham"))
        self.assertTrue(a.gaps())
        a = work(text, records([record(1, ["A"])]), mapped())
        answer, got, _, files = finish(a)
        self.assertEqual((got["map_search"]["status"], got["filter:quinn"]["status"]), ("done", "pending"))
        self.assertIn("3 SiftMap properties.", answer)
        self.assertEqual(files[0]["name"], "siftmap.csv")

    def test_filter_waits_for_capability_and_choice(self):
        table = sales([], {"in_my_records": True})
        text = BuyBox.ASK + " Then create a SiftMap filter from it."
        _, got, _, _ = finish(work(text, table, findings=[found(box())]))
        self.assertEqual(got["filter"]["status"], "blocked")
        self.assertIn("Quinn can.", got["filter"]["text"])
        _, got, _, _ = finish(work(text, table, findings=[found(box())], owner="quinn"))
        self.assertEqual(got["filter"]["status"], "pending")
        text = BuyBox.ASK + " I'll choose which list and then send it to Quinn to create a SiftMap filter."
        a = work(text, table, findings=[found(box())])
        self.assertIn("Waiting for your choice.", a.held_transfer("hand_off", {"teammate": "quinn"}))
        answer, _, proof, _ = finish(a)
        self.assertFalse(proof["ok"])

    def test_calculations_on_different_sources_all_survive(self):
        text = "Show me every SiftMap property in Wake County NC and the most common lists on my records"
        tables = [records([record(1, ["Probate"]), record(2, ["Probate"])]), mapped()]
        a = objectives.Assignment({"text": text, "objective": objectives.contract(text), "datasets": tables})
        a.calculate({"dataset": "records", "group_by": "lists"})
        a.calculate({"dataset": "siftmap"})
        a.calculate({"dataset": "siftmap", "metrics": [{"op": "count"}]})
        again = objectives.Assignment({"text": text, "objective": a.goal, "datasets": tables,
                                       "checkpoint": {"calculation": a.spec, "earlier": a.kept()}})
        answer, proof, _ = again.finish("", again.gaps())
        self.assertIn("3 matching SiftMap properties", answer)
        self.assertIn("Probate: 2", answer)
        self.assertEqual(len(proof["facts"]["other_calculations"]), 1)

    def test_the_required_calculation_is_not_displaced(self):
        text = "Filter my records to Wake County and tell me the average number of lists per property."
        tables = [records([{**record(1), "list_count": 2}]), mapped()]
        a = objectives.Assignment({"text": text, "objective": objectives.contract(text), "datasets": tables})
        a.calculate({"dataset": "records", "metrics": [{"op": "avg", "field": "list_count"}]})
        a.calculate({"dataset": "siftmap"})
        self.assertFalse(a.gaps())
        answer = a.finish("", [])[0]
        self.assertIn("average list count: 2", answer)
        self.assertIn("3 matching SiftMap properties", answer)

    def test_transfers_wait_for_their_source(self):
        a = work(FULL, sales([], {"in_my_records": True}))
        self.assertIn("No matching rows", a.held_transfer("hand_off", {"teammate": "Roma"}))
        self.assertIn("depends on", a.held_transfer("delegate", {"teammate": "quinn"}))
        a = work(FULL, sales([sale(1, True)], {"in_my_records": True}), findings=[found(box())])
        self.assertEqual(a.held_transfer("hand_off", {"teammate": "roma"}), "")
        self.assertEqual(a.held_transfer("hand_off", {"teammate": "quinn"}), "")
        self.assertIn("Passing this to Diggs.", a.hand_over("diggs", "")[0])

    def test_work_added_midway_is_kept(self):
        added = {"kind": "assignment_add", "agent": "atlas", "ok": True, "request": "Also ask Diggs about the owner",
                 "facts": "Diggs found the owner."}
        answer, _, _, _ = finish(work(OVERLAP, sales([], {"in_my_records": True}), findings=[added]))
        self.assertIn("Diggs found the owner.", answer)

    def test_handoff_notes_are_never_tracked(self):
        a = objectives.Assignment({"text": FULL, "objective": objectives.contract(FULL), "handed_off_by": "diggs"})
        self.assertFalse(a.tracked)
        self.assertEqual(a.hand_over("quinn", "Over to Quinn."), ("Over to Quinn.", {}, []))


ZIPPED = ("Find which sold properties in ZIP 27601 in Wake County NC are in my records. "
          "Mark them as sold and send those to Roma to audit.")
BOXED = OVERLAP + " Then create a buy box for Wake County NC and send it to Quinn to create a SiftMap filter."


def held(assignment, to="roma", **args):
    return assignment.held_transfer("hand_off", {"teammate": to, **args})


class Review(unittest.TestCase):
    """D01–D05 from the independent review."""

    def assert_held(self, a, status="unknown"):
        answer, got, proof, _ = finish(a)
        self.assertEqual(got["overlap"]["status"], status, answer)
        self.assertNotIn(got["status"]["status"], ("done", "not needed"))
        self.assertNotIn(got["handoff:roma"]["status"], ("done", "not needed"))
        self.assertEqual(got["handoff:roma"]["evidence"]["waiting_on"], "overlap")
        self.assertTrue(got["overlap"]["evidence"]["missing"])
        self.assertIn("Missing:", got["handoff:roma"]["text"])
        self.assertNotIn("ref", got["overlap"]["evidence"])
        self.assertIn("Nothing goes to Roma.", held(a, request="Audit 1 Sample Ln"))
        self.assertFalse(proof["ok"])
        return got["overlap"]["evidence"]

    def test_d01_requested_and_applied_scope_must_match(self):
        want = {"zips": ["27601"]}
        none = {"missing": {}, "different": {}, "unasked": {}}
        for table, diff in (
                (mine(zips=["27602"]), {"different": {"zips": ["27602"]}}),
                (mine(sale(1, True, zip="27602"), zips=["27602"]), {"different": {"zips": ["27602"]}}),
                (mine(distressors=["is_vacant_property"]),
                 {"missing": want, "unasked": {"distressors": ["is_vacant_property"]}}),
                (mine(sale(1, True, zip="27602")), {"missing": want}),
                (mine(sale(1, True)), {"missing": want}),
                (mine(sale(1, True), zips=["27601", "27602"]), {"different": {"zips": ["27601", "27602"]}})):
            facts = self.assert_held(work(ZIPPED, table))
            self.assertEqual((facts["requested"], facts["scope_diff"]), (want, {**none, **diff}))

    def test_d01_returned_rows_must_fit(self):
        facts = self.assert_held(work(ZIPPED, mine(sale(1, True, zip="27602"), zips=["27601"])))
        self.assertEqual((facts["overlap"], facts["outside"]), (None, {"zips": 1}))
        facts = self.assert_held(work(ZIPPED, mine(sale(1, True, zip=""), zips=["27601"])))
        self.assertEqual((facts["overlap"], facts["unverified"]), (None, {"zips": 1}))
        a = work(ZIPPED, mine(sale(1, True), zips="27601"))
        self.assertEqual(held(a, request="Audit 1 Sample Ln"), "")
        got = finish(a)[1]["overlap"]
        self.assertEqual((got["status"], got["evidence"]["overlap"], got["evidence"]["requested"]),
                         ("done", 1, {"zips": ["27601"]}))

    def test_d01_filters_are_read_exactly_or_held(self):
        def limits(words):
            return outcomes._sale_limits(words)
        self.assertEqual(limits("vacant homes in 27601 and 27603 with 3+ beds, 50%+ equity, valued under $300k, "
                                "built before 1990, excluding condos"),
                         ({"zips": ["27601", "27603"], "beds_min": 3, "equity_min": 50, "value_max": 300000,
                           "year_built_max": 1989, "exclude_property_types": ["condo"],
                           "distressors": ["is_vacant_property"]}, [], []))
        self.assertEqual(limits("from May to July 2026")[1], ["2026-05", "2026-06", "2026-07"])
        self.assertEqual(limits("over the last 6 months, grouped by zip, with their sale price"), ({}, [], []))
        for words in ("under 200k", "that are distressed", "since March 2026", "that are vacant and absentee",
                      "excluding vacant ones", "in my farm zips"):
            a = work(f"Find which sold properties in Wake County NC {words} are in my records. "
                     "Mark them as sold and send those to Roma to audit.", mine(sale(1, True)))
            self.assertTrue(self.assert_held(a)["unresolved"], words)
        text = "Find which sold properties in Wake County NC in September 2026 are in my records. " \
               "Mark them as sold and send those to Roma to audit."
        self.assert_held(work(text, mine(sale(1, True))))
        exact = sales([sale(1, True)], {"in_my_records": True}, months=["2026-09-01"], last_months=None)
        self.assertEqual(finish(work(text, exact))[1]["overlap"]["status"], "done")

    def test_d01_a_partial_list_is_never_released(self):
        text = "Find which sold properties in Wake County NC are in my records for as many months back as you can. " \
               "Mark them as sold and send those to Roma to audit."
        for table in (mine(sale(1, True)), mine()):
            self.assertEqual(self.assert_held(work(text, table), "partial")["missing"],
                             ["the full available history"])

    def test_d02_contradicting_reads_are_unknown(self):
        for tables, kind in (([sales([sale(1, True)]), mine()], "missing_matches"),
                             ([sales([]), mine(sale(1, True))], "outside_population"),
                             ([sales([sale(1, True)]), mine(sale(2, True))], "outside_population"),
                             ([sales([sale(1)]), sales([sale(1), sale(2)], ident="sold-2")], "different_population")):
            for order in (tables, tables[::-1]):
                facts = self.assert_held(work(FOLLOW, *order))
                self.assertIsNone(facts["overlap"])
                self.assertIn(kind, [c["kind"] for c in facts["contradictions"]])
                self.assertEqual(facts["contradictions"][0]["count"], 1)

    def test_d02_sale_dates_must_fall_in_the_window(self):
        for when in ("2021-01-01", "2026-11-01", 20260430):
            facts = self.assert_held(work(FOLLOW, sales([sale(1, True, sale_date=when)])))
            self.assertEqual(facts["outside"], {"months": 1})
        # A clean read doesn't hide a contradictory one of the same sales.
        self.assert_held(work(FOLLOW, sales([sale(1, sale_date="2021-01-01")]), mine()))
        self.assert_held(work(FOLLOW, sales([], {"in_my_records": True}, months=MONTHS[-3:])))

    def test_d02_agreeing_reads_still_work(self):
        a = work(FOLLOW, sales([sale(1, False)]), mine())
        self.assertIn("No matching rows", held(a))
        got = finish(a)[1]
        self.assertEqual((got["overlap"]["evidence"]["overlap"], got["overlap"]["evidence"]["market_sales"]), (0, 1))
        self.assertEqual(got["handoff:roma"]["status"], "not needed")
        got = finish(work(FOLLOW, sales([sale(1, True), sale(2)]), mine(sale(1, True))))[1]["overlap"]
        self.assertEqual((got["status"], got["evidence"]["overlap"], got["evidence"]["market_sales"]), ("done", 1, 2))

    def test_d03_only_bound_work_on_the_same_records_counts(self):
        table = mine(sale(1, True), sale(2, True))
        a = work(FOLLOW, table)
        ref = finish(work(FOLLOW, table))[1]["overlap"]["evidence"]["ref"]
        ask, reply = "Audit 1 Sample Ln and 2 Sample Ln", "1 Sample Ln and 2 Sample Ln had no follow-up."
        both = ("1 Sample Ln", "2 Sample Ln")
        good = audited(a, ask, reply, both)
        self.assertEqual(good["bound"], {"outcome": "handoff:roma", "ref": ref})
        unrelated = found({"arv": 80000, "address": "25 Other St"}, tool="underwrite", agent="roma",
                          source="underwrite")
        for finding, want in (
                (unrelated, "pending"),
                (sent(a, ask, reply, bind=False), "pending"),
                ({**good, "bound": {"outcome": "filter:roma", "ref": ref}}, "pending"),
                ({**good, "bound": {"outcome": "handoff:roma", "ref": "ref-old"}}, "pending"),
                ({**good, "request": "Underwrite 1 Sample Ln and 2 Sample Ln"}, "pending"),
                ({**good, "request": "Audit 1 Sample Ln"}, "pending"),
                ({**good, "request": ask + " and 25 Other St"}, "pending"),
                ({**good, "report": ""}, "unknown"),
                ({**good, "report": "25 Other St looks fine."}, "unknown"),
                ({**good, "report": f"{ref}: neither had follow-up."}, "unknown"),
                ({**good, "report": "1 Sample Ln had no follow-up."}, "partial")):
            got = finish(work(FOLLOW, table, findings=[finding]))[1]["handoff:roma"]
            self.assertEqual(got["status"], want, finding)
        for finding in (good, audited(a, f"Audit {ref}", reply, both)):
            got = finish(work(FOLLOW, table, findings=[finding]))[1]["handoff:roma"]
            facts = dict(got["evidence"])
            self.assertEqual([r["status"] for r in facts.pop("results")], ["done", "done"])
            self.assertEqual((got["status"], facts),
                             ("done", {"to": "roma", "via": "read_objective", "stage": "completed", "ref": ref,
                                       "mode": "verify", "as_of": WHEN, "verified": 2, "subjects": 2}))

    def test_d03_outgoing_transfers_are_checked(self):
        a = work(FOLLOW, mine(sale(1, True)))
        ref = finish(work(FOLLOW, mine(sale(1, True))))[1]["overlap"]["evidence"]["ref"]
        self.assertIn("isn't about", held(a, request="Underwrite 1 Sample Ln"))
        self.assertIn("25 Other St", held(a, request="Audit 25 Other St"))
        self.assertIn(ref, held(a, request="Audit these properties"))
        self.assertEqual(held(a, request=f"Audit the sales in {ref}"), "")
        call = {"teammate": "roma", "tool": "datasift_account", "request": f"Audit {ref}",
                "inputs": {"action": "record-notes", "args": {"record": "1 Sample Ln"}}, "expected": "Findings."}
        self.assertEqual(a.held_transfer("delegate", call), "")
        self.assertIn("1 Sample Ln", a.held_transfer("delegate", {**call, "inputs": {"ref": ref}}))
        # A tool that does something else can't carry out an audit, whatever the request says.
        self.assertIn("can't do this task", a.held_transfer(
            "delegate", {**call, "tool": "real_estate_comping", "inputs": {"address": "1 Sample Ln"}}))

    def test_d03_queued_accepted_and_completed_differ(self):
        table = mine(sale(1, True))
        a = work(FOLLOW, table)
        answer, proof, _ = a.hand_over("roma", "", "Audit 1 Sample Ln")
        got = {o["id"]: o for o in proof["facts"]["outcomes"]}["handoff:roma"]
        self.assertEqual((got["status"], got["evidence"]["stage"]), ("pending", "queued"))
        self.assertEqual(a.handoff["bound"]["data"]["sales"][0]["address"], "1 Sample Ln")
        self.assertIn("Queued for Roma.", answer)
        _, proof, _ = work(FOLLOW, table).hand_over("roma", "")
        self.assertEqual(proof["facts"]["outcomes"][-1]["evidence"], {})
        for status, want in (("pending", ("pending", "queued")), ("running", ("pending", "accepted")),
                             ("done", ("done", "completed")), ("failed", ("blocked", "failed"))):
            finding = audited(work(FOLLOW, table), "Audit 1 Sample Ln", "1 Sample Ln: two missed calls.",
                              status=status, data=[{"text": "Missed two calls."}])
            got = finish(work(FOLLOW, table, findings=[finding]))[1]["handoff:roma"]
            self.assertEqual((got["status"], got["evidence"]["stage"]), want)

    def test_d03_status_writes_must_hit_the_same_records(self):
        tool = skills.Tool("datasift_account", "datasift-account", {}, None)
        for records_, status, want in (("25 Other St", "Sold", "unknown"), ("1 Sample Ln", "Dead", "unknown"),
                                       ("1 Sample Ln", "Sold", "partial")):
            a = work(FOLLOW, mine(sale(1, True), sale(2, True)))
            a.record(tool, {"action": "set-status", "args": {"records": records_, "status": status}},
                     json.dumps({"ok": True, "result": {"commit": True}}), False)
            self.assertEqual(finish(a)[1]["status"]["status"], want)

    def test_d03_filter_evidence_must_match_the_buy_box(self):
        base = {"extra_year_built_min": 1960, "extra_year_built_max": 2005, "value_type": "est_value",
                "value_min": 150000, "value_max": 300000}
        rung = {**base, "distressors_method": "custom", "distressors_include": "is_vacant_property",
                "distressors_include_min_match": 1}
        result = found(box(base={"layers": [], "siftmap_filters": base},
                           buckets=[{"layers": ["Vacant"], "siftmap_filters": rung}]))
        tool = skills.Tool("siftmap_filter_presets", "siftmap-filter-presets",
                           {"input_schema": {"properties": {"commit": {}}}}, None)
        good = {**rung, "type_single_family": True, "zip_codes": '["27601, NC", "27603, NC"]',
                "zip_codes_mode": "include"}

        def attempt(filters=good, county="Wake", action="create", commit=True):
            a = work(BuyBox.ASK + " Then create a SiftMap filter from it.", mine(), findings=[result], owner="quinn")
            data = {"addresses": [{"type": "county", "search": county, "state": "NC"}], "filters": filters}
            a.record(tool, {"action": action, "name": "Wake box", "filter_data": data},
                     json.dumps({"ok": True, "result": {"commit": commit}}), False)
            return finish(a)[1]["filter"]

        self.assertEqual(attempt()["status"], "done")
        self.assertEqual(attempt(commit=False)["status"], "pending")
        self.assertEqual(attempt(action="update")["status"], "pending")
        for got, why in ((attempt(county="Durham"), "another county"),
                         (attempt({**good, "zip_codes": '["27601, NC"]'}), "ZIPs"),
                         (attempt({**good, "type_single_family": False, "type_condo": True}), "property type"),
                         (attempt({**good, "value_max": 900000}), "none of the buy box")):
            self.assertEqual(got["status"], "pending")
            self.assertIn(why, got["evidence"]["mismatch"])

        a = work(BOXED, mine(), findings=[result])
        self.assertIn("Durham County", held(a, "quinn", request="Create a SiftMap filter for Durham County"))
        self.assertIn("27701", held(a, "quinn", request="Create a SiftMap filter for 27701"))
        self.assertIn("isn't about", held(a, "quinn", request="Rename the tags for 27601 and 27603"))
        other = found({"tags": ["x"]}, tool="account_tags", agent="quinn", source="account tags")
        got = finish(work(BOXED, mine(), findings=[result, other]))[1]["filter:quinn"]
        self.assertEqual((got["status"], got["evidence"]), ("pending", {}))
        self.assertIn("doesn't count", got["text"])

    def test_d04_a_profile_is_partial_research(self):
        rows = sales([sale(1), sale(2)])
        for findings in ([], [found({"needs_type": True}, ok=False)]):
            a = work(BOXED, rows, findings=findings)
            self.assertIn("your choice of property type", held(a, "quinn"))
            got = finish(a)[1]
            facts = got["buy_box"]["evidence"]
            self.assertEqual(got["buy_box"]["status"], "partial")
            self.assertEqual((facts["research_only"], facts["awaiting"], facts["investor_sales"]),
                             (True, "property_type", 2))
            self.assertEqual(facts["missing"], ["your choice of property type",
                                                "usable buy box criteria from the buy box skill"])
            self.assertEqual((got["filter:quinn"]["status"], got["filter:quinn"]["evidence"]["waiting_on"]),
                             ("blocked", "buy_box"))
        typed = BOXED.replace("buy box", "single family buy box")
        a = work(typed, sales([sale(1), sale(2)], {"property_types": "sfr"}))
        self.assertTrue(held(a, "quinn"))
        facts = finish(a)[1]["buy_box"]["evidence"]
        self.assertEqual(facts["missing"], ["usable buy box criteria from the buy box skill"])

    def test_d04_a_later_choice_is_respected(self):
        text = BOXED + " I'll pick the property type later."
        a = work(text, sales([sale(1)]), findings=[found(box())])
        self.assertTrue(held(a, "quinn"))
        self.assertEqual(a.gaps(), [])
        self.assertEqual(finish(a)[1]["buy_box"]["evidence"]["awaiting"], "property_type")
        a = work(BuyBox.ASK + " Then send it to Quinn to create a SiftMap filter. I want to decide on the tier later.",
                 mine(), findings=[found(box())])
        self.assertIn("Waiting for your choice.", held(a, "quinn"))
        chosen = objectives.contract(text + "\nCorrection: single family")["outcomes"]
        self.assertEqual(next(i for i in chosen if i["kind"] == "buy_box")["property_types"], ["sfr"])

    def test_d04_a_real_buy_box_needs_matching_criteria(self):
        a = work(BOXED, mine(), findings=[found(box())])
        ref = finish(work(BOXED, mine(), findings=[found(box())]))[1]["buy_box"]["evidence"]["ref"]
        self.assertEqual(held(a, "quinn", request=f"Create a SiftMap filter from {ref}"), "")
        facts = finish(a)[1]["buy_box"]["evidence"]
        self.assertEqual((facts["property_types"], facts["zips"], facts["options"]), (["sfr"], ["27601", "27603"], 1))
        search = box()["siftmap_search"]
        for bad in (box(siftmap_search={**search, "property_types": ["condo"]}),
                    box(siftmap_search={**search, "zips": ["27701"]}),
                    box(avatar={"zip_source": "farm"}, siftmap_search={**search, "zips": []}),
                    box(base={"siftmap_filters": {"value_min": 1}})):
            a = work(BOXED, mine(), findings=[found(bad)])
            self.assertTrue(held(a, "quinn"))
            self.assertEqual(finish(a)[1]["buy_box"]["status"], "pending")

    def test_d05_a_narrowed_read_is_a_partial_subtotal(self):
        a = work(COMBOS, records([record(1, ["Alpha"])], {"any_county": ["Wake"], "bedrooms": [3, None]}))
        self.assertEqual(a.gaps(), [])
        answer, got, proof, _ = finish(a)
        facts = got["combinations"]["evidence"]
        self.assertEqual((got["combinations"]["status"], a.goal["status"], proof["ok"]), ("partial", "partial", False))
        self.assertEqual((facts["subtotal"], facts["in_scope"], facts["narrowed_by"], facts["detail_cap"]),
                         (True, 1, {"bedrooms": [3, None]}, 250))
        self.assertEqual(facts["missing_scope"], "the rest of all records in Wake County, NC, outside bedrooms: 3, any")
        self.assertIn("Partial subtotal: 1 distinct record in Wake County, NC.", answer)
        self.assertIn("capped at 250 records per read", answer)
        answer = finish(work(COMBOS, records([record(1, ["A"])], issues=["missing page"])))[0]
        self.assertIn("250 records per read", answer)
        a = work(COMBOS + " Send those to Roma to audit.",
                 records([record(1, ["Alpha"])], {"any_county": ["Wake"], "bedrooms": [3, None]}))
        self.assertIn("Missing:", held(a))

    def test_the_shared_checks_know_no_domain(self):
        # The same rules for an SMS audience and a teammate's follow-up, with no property vocabulary.
        self.assertEqual(evidence.compare({"campaign": "spring"}, {"campaign": "fall"})["different"],
                         {"campaign": "fall"})
        self.assertEqual(evidence.gate({"status": "partial", "title": "Audience",
                                        "evidence": {"missing": ["opt-outs"]}}), ("held", "opt-outs"))
        binding = evidence.bind("follow-up", "nova", "call back", evidence.reference("spring"), [["lead-7"]])
        finding = {"agent": "nova", "bound": evidence.stamp(binding), "request": "Call back lead-7", "ok": True,
                   "facts": "lead-7 booked.",
                   "proofs": [{"subject": 0, "source": "crm", "facts": ["Booked a demo"]}]}
        self.assertEqual(evidence.receipt(binding, finding), ("completed", ""))


def scoped(phrase):
    return (f"Find which sold properties {phrase} in Wake County NC are in my records. "
            "Mark them as sold and send those to Roma to audit.")


class FollowUpReview(unittest.TestCase):
    """D06–D08 from the independent review."""
    assert_held = Review.assert_held
    BOTH = ("1 Sample Ln", "2 Sample Ln")

    def pair(self, text=FOLLOW):
        table = mine(sale(1, True), sale(2, True))
        return table, work(text, table), finish(work(text, table))[1]["overlap"]["evidence"]["ref"]

    def outcome(self, table, finding, text=FOLLOW, who="roma"):
        return finish(work(text, table, findings=[finding]))[1][f"handoff:{who}"]

    def test_d06_exclusions_keep_their_direction(self):
        for phrase in ("except ZIP 27601", "outside of ZIP 27601", "not in ZIP 27601", "that aren't in 27601",
                       "but not located within ZIP 27601", "other than zip code 27601"):
            with self.subTest(phrase):
                facts = self.assert_held(work(scoped(phrase), mine(sale(1, True), zips=["27601"])))
                self.assertEqual(facts["scope_diff"]["unasked"], {"zips": ["27601"]})
                table = mine(sale(1, True), sale(2, True, zip="27602"))
                a = work(scoped(phrase), table)
                self.assertIn("1 Sample Ln", held(a, request="Audit 1 Sample Ln"))
                self.assertEqual(held(a, request="Audit 2 Sample Ln"), "")
                facts = finish(a)[1]["overlap"]["evidence"]
                self.assertEqual((facts["requested"], facts["overlap"]), ({"exclude_zips": ["27601"]}, 1))
        self.assert_held(work(scoped("outside ZIP 27601"), mine(sale(1, True, zip=""))))
        facts = finish(work(scoped("outside ZIP 27601"), sales([sale(1, True), sale(2, zip="27602")])))[1]
        self.assertEqual((facts["overlap"]["evidence"]["overlap"], facts["overlap"]["evidence"]["market_sales"]),
                         (0, 1))
        self.assertEqual(outcomes._sale_limits("not in condos")[0], {"exclude_property_types": ["condo"]})
        self.assertEqual(outcomes._sale_limits("with no more than 3 beds"), ({"beds_max": 3}, [], []))
        for phrase in ("that aren't vacant", "not valued over $200k", "except in September 2026"):
            self.assertIn("excluding", self.assert_held(work(scoped(phrase), mine(sale(1, True))))["unresolved"][0])

    def test_d06_unsupported_conditions_are_held_with_a_question(self):
        # Nearby fields such as a free-and-clear flag or full equity never stand in for cash or mortgage facts.
        row = sale(1, True, distressors=["Free and clear"], equity_percentage_est=100)
        for phrase in ("only cash sales", "with no mortgages", "that were bought outright", "sold for cash",
                       "where the buyer is an LLC", "with a pool", "in Cary"):
            with self.subTest(phrase):
                a = work(scoped(phrase), mine(row))
                facts = self.assert_held(a)
                self.assertEqual(facts["requested"], {})
                self.assertIn(facts["unresolved"][0], facts["question"])
                self.assertTrue(facts["question"].endswith("?"))
                self.assertIn(facts["question"], finish(a)[0])
        a = work(scoped("only cash sales"), mine(row))
        finish(a)
        self.assertEqual(a.goal["awaiting"], "condition")
        self.assertIsNone(objectives.answer_input(a.goal, "financed ones"))
        self.assertIsNone(objectives.answer_input(a.goal, "yes"))
        swapped = objectives.answer_input(a.goal, "Use ZIP 27601 instead")["outcomes"][0]
        self.assertEqual((swapped["filters"], "unresolved" in swapped), ({"zips": ["27601"]}, False))
        dropped = objectives.answer_input(a.goal, "Drop it")["outcomes"][0]
        self.assertEqual(("filters" in dropped, "unresolved" in dropped), (False, False))
        self.assert_held(work(scoped("").replace("records.", "records with an LLC buyer."), mine(row)))
        self.assert_held(work(scoped("").replace("sold properties", "cash sold properties"), mine(row)))
        for text in (scoped("in ZIP 27601"), scoped("only in ZIP 27601"),
                     "Can you check if any sold properties in ZIP 27601, Wake County, North Carolina are also in "
                     "my records?"):
            self.assertEqual(finish(work(text, mine(row, zips=["27601"])))[1]["overlap"]["status"], "done", text)

    def test_d07_intent_comes_from_the_validated_task(self):
        table, a, ref = self.pair()
        for request in (f"Do not audit {ref}.", "Don't audit 1 Sample Ln. Do something else.",
                        f"Skip the audit of {ref}", f"Instead of auditing {ref}, price them",
                        f"Audit {ref} except 2 Sample Ln", f"Audit {ref}, only 1 Sample Ln",
                        f"Never review {ref}"):
            self.assertIn("Nothing went to Roma", held(a, request=request), request)
        call = {"teammate": "roma", "tool": "read_objective", "inputs": {}, "request": f"Price {ref}",
                "expected": "An audit."}
        self.assertIn("isn't about", a.held_transfer("delegate", call))  # Side text can't supply the intent.
        self.assertIn("contradicts", a.held_transfer(
            "delegate", {**call, "request": f"Audit {ref}", "expected": "Do not audit these."}))
        for request in (f"Audit {ref}", f"Audit {ref} and find why we didn't follow up",
                        f"Audit {ref}. Don't change anything."):
            self.assertEqual(held(a, request=request), "", request)
        job = jobs.investigation("roma", f"Review {ref} quickly", {"note": "extra"}, "Thoughts")
        a.bind_transfer(job, {**call, "request": f"Review {ref} quickly"})
        want = f"Audit. Subjects: 1 Sample Ln; 2 Sample Ln ({ref})."
        self.assertEqual((job["payload"]["text"], job["payload"]["inputs"]), (want, {}))
        self.assertEqual(job["payload"]["objective"]["required_data"], ["live-read"])
        a.hand_over("roma", "", f"Audit {ref}")
        self.assertEqual(a.handoff["request"], want)

    def test_d08_a_reference_or_a_claim_proves_nothing(self):
        table, a, ref = self.pair()
        for reply, want in ((ref, "unknown"),
                            (f"I could not audit {ref} because I couldn't access the records.", "blocked"),
                            ("I couldn't audit 1 Sample Ln. I don't have access to the record.", "blocked"),
                            ("I have not reviewed 1 Sample Ln or 2 Sample Ln.", "blocked"),
                            ("1 Sample Ln and 2 Sample Ln were not reviewed.", "unknown"),
                            ("1 Sample Ln and 2 Sample Ln: reviewed.", "unknown"),
                            (f"{ref} - only 1 Sample Ln was reviewed.", "unknown"),
                            ("1 Sample Ln missed a callback.", "partial")):
            with self.subTest(reply):
                self.assertEqual(self.outcome(table, audited(a, f"Audit {ref}", reply, self.BOTH))["status"], want)
        reply = "1 Sample Ln and 2 Sample Ln both missed a callback."
        got = self.outcome(table, sent(a, f"Audit {ref}", reply))
        self.assertEqual((got["status"], got["evidence"]["verified"]), ("unknown", 0))
        self.assertIn("no live read", got["text"])
        self.assertEqual(self.outcome(table, {**sent(a, f"Audit {ref}", reply), "proofs": audited(a, f"Audit {ref}", reply, self.BOTH)["proofs"]})["status"],
                         "unknown")
        self.assertEqual(self.outcome(table, audited(a, f"Audit {ref}", reply, ("9 Elm St",)))["status"], "unknown")
        self.assertEqual(self.outcome(table, audited(a, f"Audit {ref}", reply, self.BOTH,
                                                     action="find-record"))["status"], "unknown")
        self.assertEqual(self.outcome(table, audited(a, f"Audit {ref}", reply, self.BOTH))["status"], "done")

    def test_d08_partial_completion_on_two_records(self):
        table, a, ref = self.pair()
        reply = "1 Sample Ln: missed two callbacks.\n2 Sample Ln: the seller went quiet."
        notes = [{"text": "Missed two callbacks."}]
        got = self.outcome(table, audited(a, f"Audit {ref}", reply, ("1 Sample Ln",), data=notes))
        self.assertEqual((got["status"], got["evidence"]["verified"], got["evidence"]["subjects"]),
                         ("partial", 1, 2))
        self.assertIn("Still open: 2 Sample Ln (unknown).", got["text"])
        got = self.outcome(table, audited(a, f"Audit {ref}", "1 Sample Ln: missed two callbacks.\n"
                                          "2 Sample Ln: BLOCKED the record wouldn't load", self.BOTH, data=notes))
        self.assertEqual([r["status"] for r in got["evidence"]["results"]], ["done", "blocked"])
        self.assertEqual(got["status"], "partial")

    def test_d08_advice_needs_no_lookup(self):
        text = OVERLAP + " Ask Roma for advice on how to follow up faster."
        table, a, ref = self.pair(text)
        self.assertIn("tool analysis", a.goal["completion_criteria"])
        got = self.outcome(table, sent(a, f"Give advice on {ref}", "Call new leads the same day."), text)
        self.assertEqual((got["status"], got["evidence"]["mode"]), ("done", "advise"))
        self.assertIn("Call new leads the same day.", got["text"])
        self.assertEqual(self.outcome(table, sent(a, f"Give advice on {ref}", ref), text)["status"], "unknown")
        mixed = OVERLAP + " Send those to Roma to audit and recommend fixes."
        table, a, ref = self.pair(mixed)
        self.assertEqual(self.outcome(table, sent(a, f"Audit {ref}", "1 Sample Ln and 2 Sample Ln went cold."),
                                      mixed)["status"], "unknown")

    def test_d08_the_same_receipt_rules_hold_elsewhere(self):
        text = OVERLAP + " Send those to Diggs to verify the owner."
        table, a, ref = self.pair(text)
        owner = {"uuid": "u-1", "address": "1 Sample Ln", "owner": {"company": "Fixture LLC"}}
        got = self.outcome(table, audited(a, f"Verify {ref}", "1 Sample Ln: owned by an LLC.", to="diggs",
                                          action="record", data=owner), text, "diggs")
        self.assertEqual(got["status"], "partial")
        binding = evidence.bind("invoices", "nova", "reconcile", evidence.reference("q3"), [["inv-7"], ["inv-8"]])
        base = {"agent": "nova", "bound": evidence.stamp(binding), "request": evidence.instruction(binding),
                "ok": True, "report": "inv-7: paid twice.\ninv-8: matches the ledger."}
        ledger = [{"subject": 0, "source": "ledger", "facts": ["Paid twice"]},
                  {"subject": 1, "source": "ledger", "facts": ["Matches ledger"]}]
        self.assertEqual(evidence.checked(binding["subjects"], ["inv-7", "inv-8", "inv"]), [0, 1])
        for extra, want in (({"proofs": ledger}, "completed"),
                            ({"proofs": ledger[1:]}, "partial"), ({}, "unknown"),
                            ({"proofs": ledger, "report": "inv-7: BLOCKED ledger offline"}, "blocked")):
            self.assertEqual(evidence.receipt(binding, {**base, **extra})[0], want)
        self.assertTrue(evidence.mismatch(binding, "Don't reconcile inv-7 and inv-8", ""))
        advice = evidence.bind("plan", "nova", "recommend", "ref-x", [["inv-7"]], mode=evidence.ADVISE)
        self.assertEqual(evidence.receipt(advice, {"agent": "nova", "bound": evidence.stamp(advice), "ok": True,
                                                   "request": "Recommend a plan for inv-7",
                                                   "facts": "Offer net-30 terms."}), ("completed", ""))
        self.assertTrue(evidence.excludes("campaigns outside of "))
        self.assertFalse(evidence.excludes("campaigns in "))


RALEIGH, CARY = "1 Sample Ln, Raleigh, NC 27601", "1 Sample Ln, Cary, NC 27511"


def entry(subject="1 Sample Ln", status="found", finding="No callback was made.", source="record-notes",
          quote="No callback"):
    return {"subject": subject, "status": status, "source": source, "evidence": quote, "finding": finding}


class SubjectReview(unittest.TestCase):
    """Corrected D08, D09 and D10 from the independent review."""
    TWINS = (sale(1, True, address=RALEIGH), sale(2, True, address=CARY, zip="27511"))
    PAIR = (sale(1, True), sale(2, True))

    def run_audit(self, rows, report, read=("1 Sample Ln",), text=FOLLOW, payload=None, **kw):
        table = mine(*rows)
        a = work(text, table)
        a.payload.update(payload or {})
        ref = finish(work(text, table))[1]["overlap"]["evidence"]["ref"]
        child = audited(a, f"Audit {ref}", report, read, **{"payload": payload, **kw})
        b = work(text, table, findings=[child])
        b.payload.update(payload or {})
        return finish(b)[1]["handoff:roma"]

    def verified(self, got):
        return [r["subject"] for r in got["evidence"]["results"] if r["status"] == "done"]

    def assert_verified(self, got, names, total):
        self.assertEqual(self.verified(got), names, got["text"])
        self.assertEqual((got["evidence"]["verified"], got["evidence"]["subjects"]), (len(names), total))
        want = "done" if len(names) == total else "partial" if names else "unknown"
        self.assertEqual(got["status"], want)
        after = outcomes._held_back({"id": "next", "kind": "handoff", "depends_on": got["id"]}, None,
                                    {got["id"]: got}, "Next step", "the next step")
        if want == "done":
            self.assertIsNone(after)
            return
        self.assertEqual((after["status"], after["evidence"]["waiting_on"]), ("blocked", got["id"]))
        self.assertEqual(len(got["evidence"]["missing"]), total - len(names))
        for r in got["evidence"]["results"]:
            if r["status"] != "done":
                self.assertIn(r["subject"], after["text"])

    def test_d08_analysis_is_refused_for_an_audit(self):
        a = work(FOLLOW, mine(sale(1, True)))
        call = {"teammate": "roma", "tool": "analysis", "request": "Audit 1 Sample Ln", "inputs": {},
                "expected": "Findings."}
        refused = a.held_transfer("delegate", call)
        for part in ("Nothing went to Roma", "record-notes", "Use read_objective"):
            self.assertIn(part, refused)
        job = jobs.analysis("roma", call["request"], {}, "Findings.")
        a.bind_transfer(job, call)
        self.assertNotIn("bound", job["payload"])
        self.assertEqual(a.held_transfer("delegate", {**call, "tool": "read_objective"}), "")
        with patch.object(outcomes._Evidence, "holders", return_value=[]):
            refused = a.held_transfer("delegate", call)
        self.assertIn("no account access", refused)
        self.assertNotIn("Use read_objective", refused)

    def test_d08_advice_and_no_lookup_limits_never_allow_reads(self):
        text = OVERLAP + " Ask Roma for advice on how to follow up faster."
        a = work(text, mine(sale(1, True)))
        call = {"teammate": "roma", "tool": "read_objective", "request": "Give advice on 1 Sample Ln",
                "inputs": {}, "expected": "Advice."}
        self.assertIn("Use analysis", a.held_transfer("delegate", call))
        self.assertIn("Use analysis", a.held_transfer("delegate", {
            **call, "tool": "datasift_account",
            "inputs": {"action": "record-notes", "args": {"record": "1 Sample Ln"}}}))
        a.payload["no_lookups"] = True
        self.assertEqual(a.held_transfer("delegate", {**call, "tool": "analysis"}), "")

        audit = {**call, "request": "Audit 1 Sample Ln"}
        a = work(FOLLOW, mine(sale(1, True)))
        a.payload["no_lookups"] = True
        self.assertIn("ruled out lookups", a.held_transfer("delegate", audit))
        self.assertEqual(finish(a)[1]["handoff:roma"]["evidence"], {"no_lookups": True})
        a = work(FOLLOW + " No lookups.", mine(sale(1, True)))
        self.assertIn("ruled out lookups", a.held_transfer("delegate", audit))
        from app import lookups
        self.assertTrue(lookups.refused("Audit them without looking anything up"))
        self.assertFalse(lookups.refused("Don't change anything."))

    def test_d09_each_read_and_finding_belongs_to_one_subject(self):
        self.assert_verified(self.run_audit(self.TWINS, f"{CARY} had no callback.", (CARY,)), [CARY], 2)
        both = f"{RALEIGH} had no callback. {CARY} had no callback."
        self.assert_verified(self.run_audit(self.TWINS, both, (CARY,)), [CARY], 2)
        self.assert_verified(self.run_audit(self.TWINS, both, (RALEIGH, CARY)), [RALEIGH, CARY], 2)
        self.assert_verified(self.run_audit(self.TWINS, "1 Sample Lane in Cary had no callback.", (CARY,)),
                             [CARY], 2)
        unit = "1 Sample Ln Apt 2"
        rows = (sale(1, True), sale(2, True, address=unit))
        self.assert_verified(self.run_audit(rows, "1 Sample Ln #2 had no callback.", (unit,)), [unit], 2)
        self.assert_verified(self.run_audit(rows, "1 Sample Ln had no callback.", ("1 Sample Ln",)),
                             ["1 Sample Ln"], 2)

    def test_d09_ambiguous_and_conflicting_addresses_prove_nothing(self):
        got = self.run_audit(self.TWINS, f"{RALEIGH}: no callback.\n{CARY}: no callback.", ("1 Sample Ln",))
        self.assert_verified(got, [], 2)
        self.assertIn("more than one subject", got["text"])
        self.assert_verified(self.run_audit(self.TWINS, "1 Sample Ln had no callback.", (RALEIGH, CARY)), [], 2)
        self.assert_verified(self.run_audit(self.TWINS, [entry()], (RALEIGH, CARY)), [], 2)
        a = work(FOLLOW, mine(*self.TWINS))
        self.assertIn("doesn't carry", held(a, request="Audit 1 Sample Ln"))
        self.assertEqual(held(a, request=f"Audit {RALEIGH} and {CARY}"), "")
        for other in ("1 Sample Ln, Albany, NY 12207", "1 Sample Ln, Cary, NC 27511", "1 Sample Ln, Apex, NC",
                      "1 Sample Ln Apt 9, Raleigh, NC 27601", "1 Sample Ln, Durham County"):
            with self.subTest(other):
                rows = (sale(1, True, address=RALEIGH),)
                self.assert_verified(self.run_audit(rows, "1 Sample Ln had no callback.", (other,)), [], 1)
                self.assert_verified(self.run_audit(rows, f"{other} had no callback."), [], 1)
                self.assertIn("isn't part of", held(work(FOLLOW, mine(*rows)), request=f"Audit {other}"))

    def test_d09_ids_decide_and_conflicts_are_refused(self):
        def full(target, **row):
            return ("record", {"record": target}, {"uuid": "u-1", "status": "Hot", "tasks": {"total": 2,
                                                                                           "incomplete": 1}, **row})
        say = [entry(finding="One task is still open.", source="record", quote="tasks incomplete: 1")]
        one = (sale(1, True),)
        # A matching property ID settles a differently written street.
        self.assert_verified(self.run_audit(one, say, (), calls=[full("u-1", dataflik_id=101,
                                                                      address="One Sample Lane")]),
                             ["1 Sample Ln"], 1)
        for row in ({"dataflik_id": 999, "address": "1 Sample Ln"}, {"uuid": "u-2", "address": "1 Sample Ln"},
                    {"dataflik_id": 101, "address": {"street": "1 Sample Ln", "state": "NY"}}):
            self.assert_verified(self.run_audit(one, say, (), calls=[full("u-1", **row)]), [], 1)
        # A uuid learned from a lookup carries later reads. Two records for one address prove neither.
        link = ("find-record", {"address": "1 Sample Ln"}, [{"uuid": "u-1", "address": "1 Sample Ln"}])
        self.assert_verified(self.run_audit(one, [entry()], ("u-1",), calls=[link]), ["1 Sample Ln"], 1)
        self.assert_verified(self.run_audit(one, [entry()], ("u-1",)), [], 1)
        twins = [full("1 Sample Ln", address="1 Sample Ln"), full("1 Sample Ln", uuid="u-2",
                                                                  address="1 Sample Ln")]
        got = self.run_audit(one, say, (), calls=twins)
        self.assert_verified(got, [], 1)
        self.assertIn("more than one returned record", got["text"])

    def test_d09_returned_rows_override_the_request(self):
        say = [entry(finding="One task is still open.", source="record", quote="tasks incomplete: 1")]
        for address in ("2 Sample Ln", "9 Elm St", {"street": "1 Sample Ln", "city": "Albany", "state": "NY"}):
            got = self.run_audit(self.PAIR, say, (), calls=[("record", {"record": "1 Sample Ln"}, {
                "uuid": "u-9", "address": address, "tasks": {"total": 1, "incomplete": 1}})])
            self.assert_verified(got, [], 2)
            self.assertIn("isn't the one asked for", got["evidence"]["results"][0]["said"])
        stray = [{"title": "Call", "completed": False, "prop": {"uuid": "u-9", "address": "9 Elm St"}}]
        got = self.run_audit(self.PAIR, "1 Sample Ln: the call task is still open.", action="record-tasks",
                             data=stray)
        self.assert_verified(got, [], 2)

    def test_d09_a_bulk_read_covers_each_distinct_row(self):
        def row(n, city, code, left=1):
            return datasets._property({"uuid": f"u-{n}", "status": "Hot", "tasks": {"total": 2, "incomplete": left},
                                       "address": {"street": "1 Sample Ln", "city": city, "state": "NC",
                                                   "postal_code": code, "county": "Wake"}})
        say = [entry(s, finding="One task is still open.", source="records", quote="tasks incomplete: 1")
               for s in (RALEIGH, CARY)]
        raleigh, cary = row(1, "Raleigh", "27601"), row(2, "Cary", "27511")
        self.assert_verified(self.run_audit(self.TWINS, say, (), tables=[records([raleigh, cary])]),
                             [RALEIGH, CARY], 2)
        self.assert_verified(self.run_audit(self.TWINS, say, (), tables=[records([cary])]), [CARY], 2)
        got = self.run_audit(self.TWINS, say, (), tables=[records([raleigh, cary], issues=["missing page"])])
        self.assertEqual((got["status"], got["evidence"].get("verified", 0)), ("blocked", 0))
        got = self.run_audit(self.TWINS, say, (), tables=[records([raleigh, row(3, "Raleigh", "27601"), cary])])
        self.assert_verified(got, [CARY], 2)

    def test_d09_evidence_stays_with_its_operator_and_account(self):
        mine_ = {"operator_id": "op-1", "account_id": "acct-1"}
        self.assert_verified(self.run_audit(self.PAIR[:1], [entry()], payload=mine_), ["1 Sample Ln"], 1)
        table = mine(sale(1, True))
        a = work(FOLLOW, table)
        a.payload.update(mine_)
        self.assertEqual(audited(a, "Audit 1 Sample Ln", [entry()], payload={**mine_, "operator_id": "op-2"})
                         ["proofs"], [])
        b = work(FOLLOW, table, findings=[audited(a, "Audit 1 Sample Ln", [entry()], payload=mine_)])
        b.payload.update(mine_, account_id="acct-2")
        self.assertEqual(finish(b)[1]["handoff:roma"]["evidence"]["verified"], 0)
        other = {"uuid": "u-1", "address": "1 Sample Ln", "account": "acct-2", "status": "Hot"}
        got = self.run_audit(self.PAIR[:1], "1 Sample Ln: status is Hot.", action="record", data=other,
                             payload=mine_)
        self.assertEqual((got["status"], got["evidence"]["verified"], got["evidence"]["withheld"]),
                         ("blocked", 0, True))
        self.assertNotIn("Hot", got["text"])

    def test_d09_status_writes_use_the_same_identity(self):
        tool = skills.Tool("datasift_account", "datasift-account", {}, None)
        for target, back, want in (("1 Sample Ln", None, "unknown"), (CARY, None, "partial"),
                                   (CARY, {"uuid": "u-1", "address": RALEIGH}, "unknown")):
            a = work(FOLLOW, mine(*self.TWINS))
            a.record(tool, {"action": "set-status", "args": {"records": target, "status": "Sold"}},
                     json.dumps({"ok": True, "result": {"commit": True, "read_back": back}}), False)
            self.assertEqual(finish(a)[1]["status"]["status"], want, target)

    def test_d09_a_fixed_lookup_needs_a_matching_record_and_an_observation(self):
        table = mine(sale(1, True))
        a = work(FOLLOW, table)
        call = {"teammate": "roma", "tool": "datasift_account", "request": "Audit 1 Sample Ln",
                "inputs": {"action": "record-tasks", "args": {"record": "1 Sample Ln"}}, "expected": "Findings."}
        job = {"task_type": "skill_job", "target_agent": "roma",
               "payload": {"tool": "datasift_account", "args": call["inputs"], "text": call["request"],
                           "delegated": True}}
        a.bind_transfer(job, call)

        def after(rows):
            child = lifecycle._finding({**job, "status": "done", "result": {
                "evidence": {"ok": True, "facts": {"ok": True, "result": rows}}}})
            return finish(work(FOLLOW, table, findings=[child]))[1]["handoff:roma"]
        got = after([{"title": "Call", "completed": False}])
        self.assert_verified(got, ["1 Sample Ln"], 1)
        self.assertIn("1 Sample Ln: 1 task still open.", got["text"])
        self.assert_verified(after([{"title": "Call"}]), [], 1)

    def test_d10_structured_results_are_checked_by_the_runtime(self):
        got = self.run_audit(self.PAIR, [entry(), entry("2 Sample Ln", "pending", "I'll finish this tomorrow.")],
                             ("1 Sample Ln", "2 Sample Ln"))
        self.assert_verified(got, ["1 Sample Ln"], 2)
        self.assertEqual(got["evidence"]["results"][1]["status"], "pending")
        self.assertEqual(got["evidence"]["results"][0]["source"], "record-notes")
        self.assertIn('1 Sample Ln: A note says: "No callback."', got["text"])
        self.assertNotIn("{", got["text"])
        for status, want in (("deferred", "pending"), ("blocked", "blocked"), ("unknown", "unknown"),
                             ("done", "unknown")):
            got = self.run_audit(self.PAIR, [entry(), entry("2 Sample Ln", status, "Waiting on the team.")],
                                 ("1 Sample Ln", "2 Sample Ln"))
            self.assertEqual(got["evidence"]["results"][1]["status"], want)
        self.assert_verified(self.run_audit(self.PAIR[:1], [entry(), entry()]), [], 1)
        self.assert_verified(self.run_audit(self.PAIR[:1], '{"results": [{"subject": "1 Sample Ln"'), [], 1)

    def test_d10_promises_and_unsupported_claims_stay_open(self):
        one = self.PAIR[:1]
        for said in ("Awaiting review.", "I will check tomorrow.", "We'll look at the callback later.",
                     "Scheduled for next week.", "Callback review is in progress.", "Queued.",
                     "Need to confirm the callback.", "Maybe no callback.", "The roof is leaking.",
                     "The seller was called back.", "Looks interesting.", "On my list for Friday."):
            with self.subTest(said):
                self.assert_verified(self.run_audit(one, f"1 Sample Ln: {said}"), [], 1)
                self.assert_verified(self.run_audit(one, [entry(finding=said)]), [], 1)
        # Even when the note itself uses the same words, a promise isn't a finding.
        self.assert_verified(self.run_audit(one, "1 Sample Ln: Awaiting review.",
                                            data=[{"message": "Awaiting review."}]), [], 1)
        for bad in (entry(source="record-log"), entry(source=""), entry(quote=""),
                    entry(quote="Seller hung up"), entry(finding="The roof is leaking.")):
            self.assert_verified(self.run_audit(one, [bad]), [], 1)
        self.assert_verified(self.run_audit(one, [entry(finding="No tasks are on the record.",
                                                        source="record-tasks", quote="none")],
                                            action="record-tasks", data=[]), ["1 Sample Ln"], 1)

    def test_d10_no_issues_needs_data_that_shows_it(self):
        one, said = self.PAIR[:1], "I didn't find any issues."
        healthy = [{"title": "Call seller", "completed": True}, {"title": "Send offer", "completed": True}]
        clear = [entry(status="clear", finding=said, source="record-tasks", quote="")]
        for report in (f"1 Sample Ln: {said}", clear):
            got = self.run_audit(one, report, action="record-tasks", data=healthy)
            self.assert_verified(got, ["1 Sample Ln"], 1)
            self.assertEqual(got["evidence"]["results"][0]["evidence"], "all 2 tasks completed")
            self.assert_verified(self.run_audit(one, report, action="record-tasks",
                                                data=[*healthy, {"title": "Visit", "completed": False}]), [], 1)
            self.assert_verified(self.run_audit(one, report, action="record-tasks", data=[]), [], 1)
        self.assert_verified(self.run_audit(one, f"1 Sample Ln: {said}"), [], 1)
        self.assert_verified(self.run_audit(one, f"1 Sample Ln: {said}", data=[{"message": "Left a voicemail."}]),
                             [], 1)
        # Another read of the same record that shows a problem outweighs the clean one.
        self.assert_verified(self.run_audit(one, clear, calls=[("record-tasks", {"record": "1 Sample Ln"},
                                                                healthy)]), [], 1)


class EndToEnd(unittest.TestCase):
    """Real intake, worker, checkpoint and delivery. Only the model, reads and skill results are fake."""
    setup_replay, send, row, claim, handle = (
        shared.Replay.setup_replay, shared.Replay.send, shared.Replay.row, shared.Replay.claim, shared.Replay.handle)

    def setUp(self):
        self.enterContext(patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""))
        self.enterContext(patch.multiple(bus, _mem_tasks=[], _mem_events=[]))
        self.enterContext(patch.object(state, "_mem", {}))
        self.setup_replay()
        self.reads, self.ran, self.script, self.sold = [], [], [], None
        real = skills.run_tool

        def run(tool, args, attachments=None, **kw):
            if not tool.skill:
                return real(tool, args, attachments, **kw)
            self.ran.append(tool.name)
            if tool.name == "datasift_account":
                return json.dumps({"ok": True, "result": [{"text": "Seller asked for a call. None logged."}]}), False
            attachments.append({"text": "# Wake buy box digest"})
            return json.dumps(box()), False

        def read(agent, payload):
            source = payload["args"]["source"]
            self.reads.append(source)
            table = {"records": records([record(1, ["Probate", "Vacant"]), record(2, ["X"], county="Durham")]),
                     "sold-properties": self.sold or sales([sale(1, True)], {"in_my_records": True}),
                     "siftmap": mapped()}[source]
            table = {**table, "id": payload["dataset_id"]}
            return {"ok": True, "source": source, "facts": datasets.manifest(table), "error": ""}, table

        self.enterContext(patch.object(skills, "run_tool", side_effect=run))
        self.enterContext(patch.object(datasets, "read", side_effect=read))
        self.complete.side_effect = lambda *a, **kw: response(*(self.script.pop(0) if self.script else ("Okay.",)))

    def turn(self, text, *steps):
        self.script = [s if isinstance(s, tuple) else (s,) for s in steps]
        task, = self.send(text)
        for _ in range(15):
            if not any(r["target_agent"] == "atlas" and r["status"] == "pending" for r in bus._mem_tasks):
                break
            self.handle()
        done = self.row(task)
        self.assertEqual(done["status"], "ready")
        self.assertTrue(dispatcher.deliver(done))
        return done

    RECORDS = use("read_dataset", source="records", args={"filters": {"list_count": [0, None]}, "details": True})
    SOLD = use("read_dataset", source="sold-properties",
               args={"county": "Wake", "state": "NC", "last_months": 6, "filters": {"in_my_records": True}})
    MAP = use("read_dataset", source="siftmap", args={"query": {"county": "Wake", "state": "NC"}})
    BOX = use("buy_box", county="Wake", state="NC", property_type="single family")

    def test_summary_survives_the_digest_and_the_handoff(self):
        done = self.turn(FULL, (self.RECORDS, self.SOLD, self.MAP, self.BOX),
                         use("hand_off", teammate="quinn",
                             request="Build a SiftMap filter from the buy box for 27601 and 27603."),
                         "Passing this to Quinn.")
        self.assertEqual((sorted(self.reads), self.ran), (["records", "sold-properties"], ["buy_box"]))
        text = done["result"]["text"]
        for part in ("Probate + Vacant: 1", "1 investor sale is in your records.", "420 investor sales",
                     "Queued for Quinn.", "Still open:", "# Wake buy box digest"):
            self.assertIn(part, text)
        self.assertEqual(done["payload"]["objective"]["status"], "partial")
        got = {o["id"]: o for o in done["result"]["evidence"]["facts"]["outcomes"]}
        self.assertEqual(len(got), 6)
        child, = [r for r in bus._mem_tasks if r["payload"].get("handed_off_by") == "atlas"]
        self.assertEqual((child["payload"]["bound"]["outcome"], child["payload"]["bound"]["ref"]),
                         ("filter:quinn", got["buy_box"]["evidence"]["ref"]))
        self.assertEqual(got["filter:quinn"]["evidence"]["stage"], "queued")

    def test_a_wrong_scope_list_never_reaches_the_teammate(self):
        self.sold = mine(sale(1, True, zip="27602"), sale(2, True, zip="27602"), zips=["27602"])
        read = use("read_dataset", source="sold-properties", args={
            "county": "Wake", "state": "NC", "last_months": 6,
            "filters": {"in_my_records": True, "zips": ["27602"]}})
        done = self.turn(ZIPPED, read, use("hand_off", teammate="roma", request="Audit 1 Sample Ln and 2 Sample Ln"),
                         "Over to Roma.")
        self.assertEqual(self.reads, ["sold-properties"])
        got = {o["id"]: o for o in done["result"]["evidence"]["facts"]["outcomes"]}
        self.assertEqual({k: o["status"] for k, o in got.items()},
                         {"overlap": "unknown", "status": "blocked", "handoff:roma": "blocked"})
        self.assertEqual(got["overlap"]["evidence"]["scope_diff"]["different"], {"zips": ["27602"]})
        self.assertIn("Nothing goes to Roma.", json.dumps([str(c) for c in self.complete.call_args_list]))
        self.assertFalse(done["result"].get("handoff"))
        self.assertFalse(any(r["target_agent"] == "roma" for r in bus._mem_tasks))

    def delegate(self, text, tool, request, *steps):
        self.script = [(self.SOLD,), (use("delegate", teammate="roma", tool=tool, request=request,
                                          inputs={}, expected="Why it was lost."),), *[(s,) for s in steps],
                       ("Done.",)]
        task, = self.send(text)
        for _ in range(3):
            self.handle()
        child, = [r for r in bus._mem_tasks if r["target_agent"] == "roma"]
        self.assertEqual(child["payload"]["bound"]["outcome"], "handoff:roma")
        for _ in range(6):
            if not any(r["target_agent"] == "roma" and r["status"] == "pending" for r in bus._mem_tasks):
                break
            self.handle("roma")
        self.assertIn(child["payload"]["bound"]["ref"], str(self.complete.call_args_list[-1]))
        done = self.handle()
        self.assertEqual(done["id"], task["id"])
        return child, {o["id"]: o for o in done["result"]["evidence"]["facts"]["outcomes"]}["handoff:roma"]

    def test_delegated_work_comes_back_bound(self):
        read = use("datasift_account", action="record-notes", args={"record": "1 Sample Ln"})
        child, got = self.delegate(OVERLAP + " Send those to Roma to audit.", "read_objective",
                                   "Please audit 1 Sample Ln for me", read, "1 Sample Ln had no follow-up.")
        ref = child["payload"]["bound"]["ref"]
        self.assertEqual(child["payload"]["text"], f"Audit. Subject: 1 Sample Ln ({ref}).")
        self.assertEqual(self.ran, ["datasift_account"])
        self.assertEqual((got["status"], got["evidence"]["stage"]), ("done", "completed"), got)
        self.assertIn('1 Sample Ln: A note says: "Seller asked for a call. None logged."', got["text"])

    def test_d07_a_contradictory_delegation_is_never_queued(self):
        done = self.turn(OVERLAP + " Send those to Roma to audit.", self.SOLD,
                         use("delegate", teammate="roma", tool="analysis", inputs={}, expected="Findings.",
                             request="Don't audit 1 Sample Ln. Do something else."), "Okay.")
        self.assertIn("Nothing went to Roma: it contradicts", str(self.complete.call_args_list))
        self.assertFalse(any(r["target_agent"] == "roma" for r in bus._mem_tasks))
        self.assertIn("Roma audit [pending]", done["result"]["text"])

    def test_d08_an_incompatible_delegation_queues_nothing(self):
        done = self.turn(OVERLAP + " Send those to Roma to audit.", self.SOLD,
                         use("delegate", teammate="roma", tool="analysis", inputs={}, expected="Why it was lost.",
                             request="Audit 1 Sample Ln"), "Okay.")
        said = str(self.complete.call_args_list)
        self.assertIn("Nothing went to Roma: analysis can't verify anything", said)
        self.assertIn("record-notes", said)
        self.assertFalse(any(r["target_agent"] == "roma" for r in bus._mem_tasks))
        self.assertEqual(self.ran, [])
        self.assertIn("Roma audit [pending]", done["result"]["text"])

    def test_d10_structured_results_through_the_dispatcher(self):
        self.sold = mine(sale(1, True), sale(2, True))
        reads = tuple(use("datasift_account", action="record-notes", args={"record": f"{n} Sample Ln"})
                      for n in (1, 2))
        report = json.dumps({"results": [
            entry(finding="The seller asked for a call and got no follow-up.", quote="None logged"),
            entry("2 Sample Ln", "pending", "I ran out of time.", quote="")]})
        self.script = [(self.SOLD,), (use("delegate", teammate="roma", tool="read_objective", inputs={},
                                          request="Audit 1 Sample Ln and 2 Sample Ln", expected="Findings."),),
                       reads, (report,), ("Done.",)]
        task, = self.send(OVERLAP + " Send those to Roma to audit.")
        for _ in range(12):
            ready = [r for r in bus._mem_tasks if r["status"] == "pending"]
            if not ready:
                break
            self.handle(ready[0]["target_agent"])
        done = self.row(task)
        got = {o["id"]: o for o in done["result"]["evidence"]["facts"]["outcomes"]}["handoff:roma"]
        self.assertEqual((got["status"], got["evidence"]["verified"]), ("partial", 1), got)
        self.assertIn('1 Sample Ln: A note says: "Seller asked for a call. None logged."', done["result"]["text"])
        self.assertIn("Still open: 2 Sample Ln (pending).", done["result"]["text"])
        self.assertNotIn('"results"', done["result"]["text"])

    def test_d08_advice_through_the_dispatcher(self):
        _, got = self.delegate(OVERLAP + " Send those to Roma to recommend a better follow-up cadence.",
                               "analysis", "Recommend a cadence for 1 Sample Ln",
                               "Call within a day and again after three, since most sellers go quiet early.")
        self.assertEqual((got["status"], got["evidence"]["mode"]), ("done", "advise"), got)
        self.assertEqual(self.ran, [])

    def test_a_premature_handoff_is_refused(self):
        done = self.turn(FULL, (self.RECORDS, self.SOLD),
                         use("hand_off", teammate="quinn", request="Build a SiftMap filter."), "Over to Quinn.")
        self.assertIn("SiftMap filter with Quinn [blocked]", done["result"]["text"])
        self.assertFalse(any(r["payload"].get("handed_off_by") for r in bus._mem_tasks))

    def test_an_earlier_calculation_survives_a_pause(self):
        done = self.turn("Show me every SiftMap property in Wake County NC and the most common lists on my records",
                         self.RECORDS, (use("analyze_data", dataset="records", group_by="lists"), self.MAP),
                         use("analyze_data", dataset="siftmap"), "Here.")
        self.assertIn("Probate: 1", done["result"]["text"])
        self.assertIn("3 matching SiftMap properties", done["result"]["text"])


REAL_RUN = skills.run_tool
A, B = "1 Sample Ln", "2 Sample Ln"
CLEAN = "I didn't find any issues."
OWNER = {"operator_id": "op-1", "account_id": "acct-1"}
AUDIT = OVERLAP + " Send those to Roma to audit."


def tasks(n, odd=None, **change):
    rows = [{"uuid": f"t{i}", "title": f"Step {i}", "completed": True} for i in range(n)]
    if odd is not None:
        rows[odd] = {**rows[odd], **(change or {"completed": False})}
    return rows


def pages(rows, size=100):
    return [{"rows": rows[i:i + size], "offset": i, "total": len(rows), "more": i + size < len(rows)}
            for i in range(0, len(rows), size)]


def clear(source="record-tasks", finding=CLEAN, subject=A):
    return entry(subject, "clear", finding, source, "")


def claim(finding, quote, source="record-tasks", subject=A, **more):
    return {**entry(subject, "found", finding, source, quote), **more}


def binding_for(*rows, payload=None):
    a = work(FOLLOW, mine(*(rows or (sale(1, True),))))
    a.payload.update(payload or {})
    ref = finish(a)[1]["overlap"]["evidence"]["ref"]
    return outcomes.transfer(a, "roma", args={"request": f"Audit {ref}"})[1]


def read_of(action, body, target=A, came=None, **args):
    return {"action": action, "ok": True, "target": {"record": target, **args},
            "facts": {"ok": True, "result": body}, **({"origin": came} if came else {})}


def settled(binding, reads, report, payload=None, tables=()):
    report = json.dumps({"results": report}) if isinstance(report, list) else report
    seen = outcomes.live_checks(binding, reads, list(tables), payload or {}, report)
    return evidence.assess(binding, {"report": report, **seen}, **outcomes._reading(binding))


def judge(action, body, finding, quote=None, status="found", **args):
    source = {"source": action, **outcomes._seen(action, body, {"record": A, **args})}
    return evidence.settle({"status": status, "source": action, "finding": finding, "evidence": quote or ""},
                           [source], structured=quote is not None, **outcomes._READING)


class Coverage(unittest.TestCase):
    """D11: every applicable row counts before anything is trimmed."""

    def test_no_size_or_position_hides_an_unfinished_task(self):
        rng = random.Random(11)
        rows = tasks(1000)
        for n in [*range(1, 130), 199, 200, 201, 500, 999, 1000]:
            part = rows[:n]
            self.assertIs(outcomes._tasks_seen(part)["clear"], True, n)
            self.assertIsNot(outcomes._tasks_seen(part, whole=False)["clear"], True, n)
            for at in {0, n - 1, rng.randrange(n)}:
                for odd in ({"completed": False}, {"completed": None}, {"completed": "maybe"},
                            {"completed_at": None}):
                    part[at] = {**rows[at], **odd}
                    self.assertIsNot(outcomes._tasks_seen(part)["clear"], True, (n, at, odd))
                part[at] = {"uuid": "x", "title": "Unknown"}
                self.assertIsNot(outcomes._tasks_seen(part)["clear"], True, (n, at))
                part[at] = rows[at]

    def test_a_single_page_is_complete_only_below_its_limit(self):
        for n, want in ((0, None), (1, True), (25, True), (26, True), (99, True), (100, None)):
            self.assertIs(outcomes._seen("record-tasks", tasks(n), {"record": A})["clear"], want, n)
        self.assertIs(outcomes._seen("record-tasks", {"count": 100, "results": tasks(100)})["clear"], True)
        for body in ({"count": 101, "results": tasks(100)}, {"results": tasks(5), "next": "more"},
                     {"count": 3, "results": tasks(5)}, [*tasks(3), "junk"], [*tasks(3), tasks(1)[0]]):
            seen = outcomes._seen("record-tasks", body)
            self.assertIsNot(seen["clear"], True, body)
            self.assertFalse(seen["cover"]["complete"])
        for body in ("clipped…", {"detail": "nope"}, None, 7):
            self.assertEqual(outcomes._seen("record-tasks", body)["typed"], [])

    def test_a_thousand_tasks_across_pages(self):
        binding = binding_for()

        def fetched(rows, drop=(), repeat=None):
            got = [p for i, p in enumerate(pages(rows)) if i not in drop]
            if repeat is not None:
                got[repeat] = {**got[repeat], "rows": got[repeat - 1]["rows"]}
            return [read_of("record-tasks", {"count": p["total"], "results": p["rows"]}, offset=p["offset"])
                    for p in got]

        whole = settled(binding, fetched(tasks(1000)), [clear()])
        self.assertEqual(whole["status"], "done", whole)
        self.assertIn("1,000", whole["results"][0]["said"])
        late = tasks(1000, 999)
        self.assertNotEqual(settled(binding, fetched(late), [clear()])["status"], "done")
        self.assertNotEqual(settled(binding, fetched(late), [claim("All tasks are complete.", "tasks done: 999")])
                            ["status"], "done")
        got = settled(binding, fetched(late), [claim("The Step 999 task is open.", "Step 999")])
        self.assertEqual(got["status"], "done", got)
        self.assertIn("Step 999", got["results"][0]["said"])
        for broken in (fetched(tasks(1000), drop={4}), fetched(tasks(1000), drop={9}),
                       fetched(tasks(1000), drop={0}), fetched(tasks(1000), repeat=5), fetched(tasks(1000))[:1]):
            got = settled(binding, broken, [clear()])
            self.assertNotEqual(got["status"], "done")
            row = got["results"][0]
            self.assertIn("marked complete", row["partial"])
            self.assertIn("1,000", row["partial"])
            self.assertIn("unverified", row["partial"])
        one = settled(binding, fetched(tasks(1000))[:1], [claim("100 tasks are complete.", "tasks done: 100")])
        self.assertNotEqual(one["status"], "done")
        floor = settled(binding, fetched(tasks(1000))[:1],
                        [claim("At least 100 tasks are complete.", "tasks done: 100")])
        self.assertEqual(floor["status"], "done", floor)
        self.assertIn("At least 100", floor["results"][0]["said"])
        self.assertIn("900", floor["results"][0]["limit"])

    def test_assembling_pages_knows_no_domain(self):
        rows = [{"id": i} for i in range(250)]
        got, cover = evidence.assemble(list(reversed(pages(rows))))
        self.assertEqual((got, cover["complete"]), (rows, True))
        p = pages(rows)
        for broken in ([p[0], p[2]], [p[0], p[0], p[1], p[2]], [p[0], {**p[1], "total": 300}, p[2]],
                       [p[0], {"offset": 100, "rows": None}], [{**q, "total": None} for q in p]):
            self.assertFalse(evidence.assemble(broken)[1]["complete"])
        self.assertEqual(evidence.limit_text(evidence.coverage(3, total=3)), "")

    def test_late_rows_in_logs_and_notes_still_count(self):
        quiet = [{"event_type": "property.tags.added"}]
        none = ("No follow up in the activity log.", "no follow up in the activity log")
        self.assertEqual(judge("record-log", quiet * 40, *none)["status"], "done")
        for at in (0, 30, 31, 45):
            rows = quiet * at + [{"event_type": "owner.call.made"}] + quiet * 3
            self.assertNotEqual(judge("record-log", rows, *none)["status"], "done", at)
        self.assertNotEqual(judge("record-log", quiet * 50, *none)["status"], "done")
        self.assertNotEqual(judge("record-log", [*quiet, {"timestamp": "x"}], *none)["status"], "done")
        binding = binding_for()
        filler = [{"message": f"Filler entry {i}."} for i in range(300)]
        for at in (0, 26, 150, 299):
            rows = [*filler[:at], {"message": "Roof leaks over the kitchen."}, *filler[at:]]
            got = settled(binding, [read_of("record-notes", rows, limit=500)],
                          [claim("The roof is leaking.", "Roof leaks", "record-notes")])
            self.assertEqual(got["status"], "done", (at, got))
            rows = [{"message": "All clear."}, *filler[:at], {"message": "No callback."}]
            self.assertNotEqual(settled(binding, [read_of("record-notes", rows, limit=500)],
                                        [clear("record-notes")])["status"], "done")
            # A problem stated without a negation counts the same, wherever it sits.
            rows = [{"message": "All clear."}] * 300
            rows[at] = {"message": "Roof leaks over the kitchen."}
            got = settled(binding, [read_of("record-notes", rows, limit=500)], [clear("record-notes")])
            self.assertNotEqual(got["status"], "done")
            self.assertIn("All clear.", got["results"][0]["partial"])
        rows = [{"message": "All clear."}] * 300
        self.assertEqual(settled(binding, [read_of("record-notes", rows, limit=500)],
                                 [clear("record-notes")])["status"], "done")
        for mixed in ("All clear except the roof.", "All clear, but the roof leaks.", "Was all clear."):
            self.assertNotEqual(judge("record-notes", [{"message": mixed}], CLEAN, "", "clear")["status"], "done")
        both = [read_of("record-notes", [{"message": "All clear."}]),
                read_of("record-notes", [{"message": "Roof leaks."}], limit=50)]
        self.assertNotEqual(settled(binding, both, [clear("record-notes")])["status"], "done")
        # Another source's basis still stands beside free text, scoped to itself and not stored as an all-clear.
        done_ = read_of("record-tasks", tasks(2))
        self.assertTrue(settled(binding, [done_], [clear()])["results"][0]["clear"])
        for extra in (read_of("record-notes", [{"message": "Roof leaks."}]),
                      read_of("record-notes", [{"message": "All clear."}] * 299 + [{"message": "Roof leaks."}],
                              limit=500)):
            row = settled(binding, [done_, extra], [clear()])["results"][0]
            self.assertEqual(row["status"], "done")
            self.assertNotIn("clear", row)
            self.assertIn("notes", evidence.shown([row]))

    def test_every_form_of_outreach_rules_out_an_absence(self):
        quiet = {"event_type": "property.tags.added"}

        def moved(key, pair):
            return {"event_type": "property.updated", "payload": {"property": {key: pair}}}
        none = ("No follow up in the activity log.", "no follow up in the activity log")
        for row in ({"event_type": "property.predictivecall.attempts.increased"},
                    {"event_type": "property.sms.attempts.increased"},
                    {"event_type": "property.predictivecall.attempts"},
                    {"event_type": "owner.email.sent"}, {"event_type": "owner.ringlesscall.sent"},
                    moved("predictivecall_attempts", [None, 1]), moved("sms_attempts", ["2", "3"]),
                    moved("rvm_attempts", 4)):
            with self.subTest(row):
                self.assertNotEqual(judge("record-log", [quiet, row], *none)["status"], "done")
                if "call" in json.dumps(row):
                    self.assertNotEqual(judge("record-log", [quiet, row], "No calls were made.")["status"], "done")
        for row in ({"event_type": "property.predictivecall.attempts.decreased"},
                    moved("predictivecall_attempts", [3, 3]), moved("status", ["a", "b"])):
            self.assertEqual(judge("record-log", [quiet, row], *none)["status"], "done", row)
        got = judge("record-log", [{"event_type": "property.predictivecall.attempts.increased"}],
                    "A call was logged.")
        self.assertIn("call attempt count went up", got.get("said", ""))

    def test_a_filtered_read_speaks_only_for_its_filter(self):
        for args, said, ok in (({"completed": False}, "No open tasks.", True),
                               ({"completed": False}, "No tasks are on the record.", False),
                               ({"completed": False}, "No follow-up happened.", False),
                               ({"completed": True}, "No open tasks.", False),
                               ({}, "No tasks are on the record.", True),
                               ({"assigned": "me"}, "No tasks are on the record.", False),
                               ({"completed": "false"}, "No open tasks.", False)):
            with self.subTest(said, **args):
                self.assertEqual(judge("record-tasks", [], said, "none", **args)["status"] == "done", ok)
        self.assertNotEqual(judge("record-tasks", tasks(3), CLEAN, "", "clear", completed=True)["status"], "done")
        self.assertNotEqual(judge("record-tasks", tasks(3), "All tasks are complete.", "tasks done: 3",
                                  completed=True)["status"], "done")


class Trust(unittest.TestCase):
    """D12: the runtime writes what was verified. Model wording only points at it."""
    run_audit, verified, assert_verified = (SubjectReview.run_audit, SubjectReview.verified,
                                            SubjectReview.assert_verified)
    ONE = (sale(1, True),)
    RECORD = {"address": A, "uuid": "u-1", "status": "Hot", "tasks": {"total": 2, "incomplete": 1},
              "predictivecall_attempts": 4, "estimate_value": 250000}

    def test_counts_and_direction_must_match(self):
        for total, left in ((1, 0), (2, 1), (5, 5), (12, 3), (40, 0)):
            row = {**self.RECORD, "tasks": {"total": total, "incomplete": left}}
            quote = f"tasks incomplete: {left}"
            for said, ok in ((f"{left} tasks are open.", True), (f"{left + 1} tasks are open.", False),
                             ("No open tasks.", left == 0), ("All tasks are completed.", left == 0),
                             (f"{left} of {total} tasks are open.", True),
                             (f"{left} of {total + 3} tasks are open.", False),
                             (f"There are {total} tasks.", True), (f"There are {total + 7} tasks.", False),
                             (f"More than {left} tasks are open.", False),
                             (f"At least {left + 1} tasks are open.", False),
                             (f"{left} tasks were opened last week.", False)):
                with self.subTest(said, total=total, left=left):
                    self.assertEqual(judge("record", row, said, quote)["status"] == "done", ok)
        for said in ("No open tasks.", "All tasks are completed.", "There are 59 incomplete tasks.",
                     "The tasks are done."):
            self.assert_verified(self.run_audit(self.ONE, [claim(said, "tasks incomplete: 1", "record")],
                                                action="record", data=self.RECORD), [], 1)
            self.assert_verified(self.run_audit(self.ONE, f"{A}: {said}", action="record", data=self.RECORD), [], 1)
        for report in ([claim("One task remains outstanding.", "tasks incomplete: 1", "record")],
                       f"{A}: one task is still open."):
            got = self.run_audit(self.ONE, report, action="record", data=self.RECORD)
            self.assert_verified(got, [A], 1)
            self.assertIn("1 of 2 tasks is open.", got["text"])
            self.assertEqual(got["evidence"]["results"][0]["facts"][0]["n"], 1)

    def test_a_clear_result_shows_only_its_basis(self):
        rows = [{"title": "Call seller", "completed": True}]
        for said in ("The seller accepted the offer for $550,000.", "All 7 tasks are complete.",
                     "The call task is complete and the seller signed."):
            got = self.run_audit(self.ONE, [clear(finding=said)], action="record-tasks", data=rows)
            self.assertNotIn("550,000", json.dumps(got))
            self.assertNotIn("signed", json.dumps(got))
            self.assertNotIn("7 tasks", json.dumps(got))
            if got["status"] == "done":
                self.assertIn("only task is marked complete", got["evidence"]["results"][0]["said"])
        got = self.run_audit(self.ONE, [clear(finding="The call task is complete.")], action="record-tasks",
                             data=rows)
        self.assert_verified(got, [A], 1)
        self.assertEqual(got["evidence"]["results"][0]["said"], "The only task is marked complete.")

    def test_planned_work_is_not_what_happened(self):
        rows = [{"title": "Call seller", "completed": "2026-11-01T10:00:00Z"},
                {"title": "Sign contract", "completed": True}]
        for said in ("The seller was called.", "We reached the seller by phone.", "The seller signed the contract.",
                     "The contract was signed."):
            got = judge("record-tasks", rows, said)
            self.assertNotEqual(got["status"], "done", said)
        got = self.run_audit(self.ONE, [claim("The seller was called.", "Call seller",
                                              comment="Worth a follow-up text.")], action="record-tasks", data=rows)
        self.assert_verified(got, [], 1)
        self.assertIn('The task "Call seller" is marked complete.', got["text"])
        self.assertIn("(unverified): Worth a follow-up text.", got["text"])
        got = self.run_audit(self.ONE, [claim("The call task is complete.", "completed: true",
                                              comment="The seller probably moved on.")],
                             action="record-tasks", data=rows)
        self.assert_verified(got, [A], 1)
        row = got["evidence"]["results"][0]
        self.assertNotIn("moved on", row["said"] + row["evidence"] + json.dumps(row["facts"]))
        self.assertEqual(row["comment"], "The seller probably moved on.")

    def test_each_kind_of_fact_stands_alone(self):
        log = [{"event_type": "owner.call.made", "timestamp": "2026-11-02T10:00:00"},
               {"event_type": "owner.call.noanswer", "timestamp": "2026-11-02T10:01:00"},
               {"event_type": "property.offer.added", "timestamp": "2026-11-04",
                "payload": {"property": {"status": "refused", "offer_amount": 150000}}}]
        for said, ok in (("A call was made on 2026-11-02.", True), ("A call was made on 2026-11-09.", False),
                         ("A call went unanswered.", True), ("The seller answered the call.", False),
                         ("No calls were answered.", True), ("The seller rejected the $150,000 offer.", True),
                         ("The seller rejected the $200,000 offer.", False),
                         ("The seller accepted the offer.", False), ("The seller is under contract.", False),
                         ("A call was made yesterday.", False)):
            with self.subTest(said):
                self.assertEqual(judge("record-log", log, said)["status"] == "done", ok)
        for said, ok in (("4 call attempts.", True), ("4 calls were answered.", False), ("Status is Hot.", True),
                         ("Status is Cold.", False), ("Status is not Hot.", False),
                         ("Estimated value is $250k.", True), ("Estimated value is $300,000.", False)):
            with self.subTest(said):
                self.assertEqual(judge("record", self.RECORD, said)["status"] == "done", ok)
        notes = [{"message": "Seller wants 200k."}]
        got = judge("record-notes", notes, "The seller wants $200,000.")
        self.assertEqual(got["said"], 'A note says: "Seller wants 200k."')
        self.assertNotEqual(judge("record-notes", notes, "The seller wants $250k.")["status"], "done")

    def test_what_the_data_implies_or_denies_is_respected(self):
        def log(*kinds):
            return [{"event_type": k} for k in kinds]
        none = ("No follow up in the activity log.", "no follow up in the activity log")
        for kind in ("owner.call.received", "owner.call.missed", "owner.sms.received", "owner.sms.failed"):
            self.assertNotEqual(judge("record-log", log(kind), *none)["status"], "done", kind)
        for rows, said in ((log("owner.call.answered"), "No calls were made."),
                           (log("owner.call.made", "owner.call.answered", "owner.call.noanswer"), "1 call was made."),
                           (log("owner.sms.delivered"), "No texts were sent.")):
            self.assertNotEqual(judge("record-log", rows, said)["status"], "done", said)
        pair = log("owner.call.made", "owner.call.answered")
        self.assertEqual(judge("record-log", pair, "1 call was made.")["said"], "1 call was made in the activity log.")
        for note, ok in (("All clear.", True), ("No issues.", True), ("Not all clear.", False),
                         ("This isn't on track.", False), ("Maybe all clear.", False), ("All clear?", False)):
            self.assertEqual(judge("record-notes", [{"message": note}], CLEAN, "", "clear")["status"] == "done",
                             ok, note)
        row = {"address": A, "tasks": {"total": 3, "complete": 2, "incomplete": 1}}
        self.assertEqual(judge("record", row, "2 tasks are done.")["status"], "done")
        row = {"address": A, "tasks": {"total": 3, "complete": 1, "incomplete": 0}}
        self.assertNotEqual(judge("record", row, CLEAN, "", "clear")["status"], "done")
        self.assertNotEqual(judge("record", row, "3 tasks are done.")["status"], "done")
        for said in ("1 task is open in 2025.", "Estimated value is $250,000 or $300,000."):
            self.assertNotEqual(judge("record", self.RECORD, said)["status"], "done", said)
        rows = [{"title": "Call seller", "completed": True}, {"title": "Call seller again", "completed": False}]
        self.assertNotEqual(judge("record-tasks", rows, "The Call seller task is open.")["status"], "done")
        self.assertNotEqual(judge("record-tasks", rows, "All Call seller tasks are done.")["status"], "done")
        self.assertEqual(judge("record-tasks", rows, "The Call seller again task is open.")["status"], "done")
        people = {"secondary_owners": ["Jane Roe"], "personal_representative": "Sam Roe", "status": "Hot"}
        self.assertNotIn("Roe", json.dumps(outcomes._facts_of(people)))

    def test_reads_that_disagree_prove_nothing(self):
        binding = binding_for()
        say = [claim("One task is open.", "tasks incomplete: 1", "record")]
        agree = [read_of("record", self.RECORD), read_of("record-tasks", tasks(2, 0))]
        self.assertEqual(settled(binding, agree, say)["status"], "done")
        for other in (read_of("record-tasks", tasks(2)), read_of("record-tasks", tasks(3, 0)),
                      read_of("record", {**self.RECORD, "tasks": {"total": 2, "incomplete": 2}})):
            for reads in ([agree[0], other], [other, agree[0]]):
                self.assertNotEqual(settled(binding, reads, say)["status"], "done")
        notes = [{"message": "Seller agreed to sell."}, {"message": "Seller never agreed to sell."}]
        got = judge("record-notes", notes, "Seller agreed to sell.")
        self.assertIn("never agreed", got["said"])

    def test_the_same_rules_hold_for_another_kind_of_work(self):
        source = {"subject": 0, "source": "ledger", "clear": None, "typed": [
            {"t": "count", "of": "invoice", "state": "open", "n": 3, "total": 8, "exact": True},
            {"t": "value", "field": "balance", "value": 1200}]}
        binding = evidence.bind("o", "ledger-bot", "review", "ref-x", [["North depot"]])

        def run(said, quote="open invoices: 3"):
            report = json.dumps({"results": [claim(said, quote, "ledger", "North depot")]})
            return evidence.assess(binding, {"report": report, "proofs": [source]})
        self.assertEqual(run("Three invoices are outstanding.")["results"][0]["said"], "3 of 8 invoices are open.")
        self.assertEqual(run("The balance is 1,200.", "balance: 1200")["status"], "done")
        for said in ("Five invoices are open.", "No invoices are open.", "All invoices are closed."):
            self.assertNotEqual(run(said)["status"], "done", said)


class Isolation(unittest.TestCase):
    """D13: each observation stays with its record, operator, account and connection."""
    run_audit, verified, assert_verified = (SubjectReview.run_audit, SubjectReview.verified,
                                            SubjectReview.assert_verified)

    @staticmethod
    def note(where, message="No callback.", **extra):
        return {"message": message, "prop": {"address": where}, **extra}

    def test_rows_count_only_for_their_own_record(self):
        binding = binding_for(sale(1, True), sale(2, True))
        mixed = [self.note(A, "Status changed."), self.note(B)]
        for wrap in (list, lambda r: {"results": r}, lambda r: {"data": r}, lambda r: {"items": r, "count": len(r)}):
            for rows in (mixed, mixed[::-1]):
                got = settled(binding, [read_of("record-notes", wrap(rows))], [entry()])
                self.assertNotEqual(got["status"], "done")
            got = settled(binding, [read_of("record-notes", wrap([self.note(A)]))], [entry()])
            self.assertEqual(got["results"][0]["status"], "done")
            self.assertEqual(settled(binding, [read_of("record-notes", wrap([self.note(B)]))],
                                     [entry(), entry(B)])["status"], "unknown")
        outer = {"prop": {"address": B}, "results": [{"message": "No callback."}]}
        self.assertEqual(settled(binding, [read_of("record-notes", outer)], [entry()])["status"], "unknown")
        # A stray row leaves the rest incomplete, so it can't prove an absence.
        rows = [{"title": "Call", "completed": True, "prop": {"address": A}},
                {"title": "Visit", "completed": True, "prop": {"address": B}}]
        self.assertEqual(settled(binding, [read_of("record-tasks", rows)], [clear()])["status"], "unknown")
        self.assertEqual(settled(binding, [read_of("record-tasks", rows[:1])], [clear()])["results"][0]["status"],
                         "done")

    def test_a_bulk_list_keeps_each_record_apart(self):
        binding = binding_for(sale(1, True), sale(2, True))
        rows = [self.note(A, "Roof leaks."), self.note(B)]
        bulk = {"action": "record-notes", "ok": True, "target": {}, "facts": {"result": rows}}
        good = [claim("The roof leaks.", "Roof leaks", "record-notes"), entry(B)]
        self.assertEqual(settled(binding, [bulk], good)["status"], "done")
        self.assertEqual(settled(binding, [bulk], [entry(), entry(B)])["status"], "partial")
        done = [{"title": "Call", "completed": True, "prop": {"address": w}} for w in (A, B)]
        bulk = {"action": "record-tasks", "ok": True, "target": {}, "facts": {"result": done}}
        self.assertEqual(settled(binding, [bulk], [clear(), clear(subject=B)])["status"], "done")
        bulk["facts"] = {"result": [*done, {"title": "Orphan", "completed": False}]}
        self.assertEqual(settled(binding, [bulk], [clear(), clear(subject=B)])["status"], "unknown")

    def test_the_resolved_record_decides(self):
        binding = binding_for()
        place = {"uuid": "u-1", "address": A}
        came = {"scope": binding["scope"], "record": "u-1", "place": place}
        row = {"message": "No callback.", "prop": "u-1"}
        self.assertEqual(settled(binding, [read_of("record-notes", [row], came=came)], [entry()])["status"], "done")
        other = {**row, "prop": {"uuid": "u-2", "address": A}}
        self.assertNotEqual(settled(binding, [read_of("record-notes", [other], came=came)], [entry()])["status"],
                            "done")
        wrong = {**came, "record": "u-9", "place": {"uuid": "u-9", "address": "9 Elm St"}}
        self.assertNotEqual(settled(binding, [read_of("record-notes", [{"message": "No callback."}], came=wrong)],
                                    [entry()])["status"], "done")
        twins = {"action": "record-notes", "ok": False, "target": {"record": A}, "facts": {},
                 "origin": {"scope": binding["scope"], "matches": [
                     {"uuid": "u-1", "address": RALEIGH}, {"uuid": "u-2", "address": f"{A}, Cary, NC 27601"}]}}
        got = settled(binding, [twins, read_of("record-notes", [row], "u-1", came)], [entry()])
        self.assertNotEqual(got["status"], "done")
        self.assertEqual([c["id"] for c in got["results"][0]["choices"]], ["u-1", "u-2"])

    def test_another_owner_anywhere_withholds_everything(self):
        binding = binding_for(payload=OWNER)
        secret = "No callback about SECRETWORD."
        for key, value in (("account_id", "acct-2"), ("account_uuid", "acct-2"), ("account", {"uuid": "acct-2"}),
                           ("operator_id", "op-2")):
            bodies = ([self.note(A, secret, **{key: value})],
                      [{"message": secret, "prop": {"address": A, key: value}}],
                      {key: value, "results": [self.note(A, secret)]},
                      [self.note(A, "Fine.", account_id="acct-1"), self.note(A, secret, **{key: value})])
            for body in bodies:
                seen = outcomes.live_checks(binding, [read_of("record-notes", body)], [], OWNER, "")
                self.assertEqual(seen, {"proofs": [], "refused": {}, "withheld": True}, body)
        ok = [self.note(A, account_id="acct-1", operator_id="op-1")]
        self.assertEqual(settled(binding, [read_of("record-notes", ok)], [entry()], OWNER)["status"], "done")
        # With no account named on the work, two accounts in the data still conflict.
        loose = binding_for()
        two = [self.note(A, account_id="acct-1"), self.note(A, "Fine.", account_id="acct-2")]
        self.assertTrue(settled(loose, [read_of("record-notes", two)], [entry()])["withheld"])
        got = self.run_audit((sale(1, True),), [{**entry(quote="SECRETWORD"), "comment": "SECRETWORD"}],
                             data=[self.note(A, secret, account_id="acct-2")], payload=OWNER)
        self.assertEqual(got["status"], "blocked")
        for leak in ("SECRETWORD", "acct-2"):
            self.assertNotIn(leak, json.dumps(got))

    def test_the_same_address_in_two_accounts_stays_apart(self):
        one, two = OWNER, {**OWNER, "account_id": "acct-2"}
        b1, b2 = binding_for(payload=one), binding_for(payload=two)
        seen = outcomes.live_checks(b1, [read_of("record-notes", [{"message": "No callback."}])], [], one, "")
        report = json.dumps({"results": [entry()]})
        self.assertEqual(evidence.assess(b1, {"report": report, **seen})["status"], "done")
        self.assertTrue(evidence.assess(b2, {"report": report, **seen})["withheld"])
        self.assertTrue(outcomes.live_checks(b1, [], [], two, "")["withheld"])

    def test_work_on_the_bus_needs_stamped_reads(self):
        payload = {**OWNER, "task_id": "task-1"}
        binding = binding_for(payload=payload)
        self.assertTrue(binding["sealed"])
        rows = [{"message": "No callback."}]
        stamped = read_of("record-notes", rows, came=origin.stamp(payload))
        self.assertEqual(settled(binding, [stamped], [entry()], payload)["status"], "done")
        for bad in (read_of("record-notes", rows), read_of("record-notes", rows, came={"scope": "ref-other"})):
            self.assertTrue(settled(binding, [bad], [entry()], payload)["withheld"])
        self.assertTrue(outcomes.live_checks(binding, [stamped], [records([])], payload, "")["withheld"])
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-other"}):
            self.assertTrue(settled(binding, [stamped], [entry()], payload)["withheld"])
        sent = {"agent": "roma", "bound": {**binding, "scope": ""}, "request": binding["instruction"], "ok": True,
                "stage": "completed"}
        self.assertEqual(evidence.receipt(binding, sent), ("blocked", evidence.WITHHELD))
        child = {"task_type": "skill_job", "target_agent": "roma", "status": "done",
                 "payload": {**OWNER, "bound": binding, "tool": "datasift_account", "delegated": True,
                             "args": {"action": "record-notes", "args": {"record": A}}},
                 "result": {"evidence": {"ok": True, "facts": {"ok": True, "result": [{"message": "SECRETWORD"}]}}}}
        self.assertNotIn("SECRETWORD", str(lifecycle._finding(child, payload)))
        child["result"]["evidence"]["origin"] = origin.stamp(payload)
        self.assertIn("SECRETWORD", str(lifecycle._finding(child, payload)))

    def test_the_connection_is_never_stored(self):
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-secret-value"}):
            stamp = origin.stamp(OWNER)
            self.assertNotIn("offline-secret-value", json.dumps(stamp))
            child = {**OWNER, **origin.seal(OWNER)}
            self.assertFalse(origin.stale(child))
            self.assertTrue(origin.stale({**child, "operator_id": "op-2"}))
        self.assertTrue(origin.stale(child))


class Crm:
    """A fake DataSift behind the real client. Records every request."""

    def __init__(self):
        self.records = {example.ident(1): self.place(1, "Raleigh", "27601")}
        self.lists = {"task": [], "message": [], "logs": [], "document": []}
        self.calls = []

    @staticmethod
    def place(n, city, code):
        return {"uuid": example.ident(n), "status": "Hot",
                "address": {"street": A, "city": city, "state": "NC", "postal_code": code}}

    def request(self, path, *, method="GET", params=None, body=None, **_):
        params = params or {}
        self.calls.append(path)
        if path.endswith("/property/autocomplete/"):
            return {"results": list(self.records.values())}
        part = "task" if path.endswith("/task/") else path.rstrip("/").rsplit("/", 1)[-1]
        if part in self.records:
            return self.records[part]
        if part in ("custom-field", "card"):
            return {"count": 0, "results": []}
        rows = self.lists[part]
        start, size = params.get("offset", 0), params.get("limit", 100)
        return {"count": len(rows), "results": rows[start:start + size],
                "next": "more" if start + size < len(rows) else None}


class Delivered(unittest.TestCase):
    """What the operator is sent and what is stored, through intake, workers and delivery."""
    setup_replay, send, row, claim, handle, change = (
        shared.Replay.setup_replay, shared.Replay.send, shared.Replay.row, shared.Replay.claim, shared.Replay.handle,
        shared.Replay.change)
    setUp, turn = EndToEnd.setUp, EndToEnd.turn
    SOLD = EndToEnd.SOLD

    def connect(self, **owner):
        self.crm = Crm()
        crm = self.crm
        self.enterContext(patch.object(origin.client(), "request",
                                       lambda _, path, **kw: crm.request(path, **kw)))
        self.enterContext(patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-one"}))
        skills.run_tool.side_effect = REAL_RUN
        self.owner = owner

    def start(self, text=AUDIT):
        task, = self.send(text)
        if self.owner:
            self.change(task, payload={**self.row(task)["payload"], **self.owner})
        return task

    def drain(self, task):
        for _ in range(20):
            ready = [r for r in bus._mem_tasks if r["status"] == "pending"]
            if not ready:
                break
            self.handle(ready[0]["target_agent"])
        done = self.row(task)
        self.assertEqual(done["status"], "ready", done.get("error"))
        return done

    def deliver(self, done):
        self.post.reset_mock()
        self.assertTrue(dispatcher.deliver(done))
        return "\n".join(str(c.args[1]) for c in self.post.call_args_list)

    @staticmethod
    def stored(done, key="handoff:roma"):
        return {o["id"]: o for o in done["result"]["evidence"]["facts"]["outcomes"]}[key]

    @staticmethod
    def ask(tool="read_objective", request=f"Audit {A}", **inputs):
        return (use("delegate", teammate="roma", tool=tool, request=request, inputs=inputs, expected="Findings."),)

    @staticmethod
    def fetch(action="record-tasks", target=A, **args):
        return (use("datasift_account", action=action, args={"record": target, **args}),)

    def audit(self, *report, action="record-tasks"):
        self.script = [(self.SOLD,), self.ask(), self.fetch(action), (json.dumps({"results": list(report)}),),
                       ("Everything checks out.",)]
        return self.drain(self.start())

    def test_ordinary_questions_and_advice_pass_through(self):
        said = "Probate leads usually need a slower, gentler cadence than tax liens."
        done = self.turn("What's a good way to approach probate sellers?", said)
        self.assertEqual(done["result"]["text"], said)
        self.assertEqual((self.reads, self.ran), ([], []))
        self.connect()
        advice = "Call within a day and again after three, since most sellers go quiet early."
        self.script = [(self.SOLD,), self.ask("analysis", f"Recommend a cadence for {A}"), (advice,), ("Done.",)]
        done = self.drain(self.start(OVERLAP + " Send those to Roma to recommend a better follow-up cadence."))
        self.assertIn(advice, self.deliver(done))
        self.assertEqual(self.stored(done)["evidence"]["mode"], "advise")
        self.assertEqual(self.crm.calls, [])

    def test_verified_facts_are_delivered_and_stored(self):
        self.connect()
        self.crm.lists["task"] = tasks(3, 2, completed=None, title="Call seller")
        done = self.audit(claim("One task is still open.", "completed: null", comment="Call them today."))
        text = self.deliver(done)
        self.assertIn("1 of 3 tasks is open.", text)
        self.assertIn("(unverified): Call them today.", text)
        self.assertNotIn("Everything checks out", text)
        row, = self.stored(self.row(done))["evidence"]["results"]
        self.assertEqual((row["status"], row["source"], row["facts"][0]["n"], row["facts"][0]["total"]),
                         ("done", "record-tasks", 1, 3))
        self.assertEqual(len([c for c in self.crm.calls if c.endswith("/task/")]), 1)

    def test_an_incomplete_read_gives_the_supported_part_and_its_limit(self):
        self.connect()
        self.crm.lists["task"] = [{**t, "description": "x" * 600} for t in tasks(1000, 999)]
        done = self.audit(clear())
        text = self.deliver(done)
        got = self.stored(done)
        self.assertNotEqual(got["status"], "done")
        self.assertEqual(got["evidence"]["verified"], 0)
        for part in ("100", "900", "marked complete"):
            self.assertIn(part, text)
            self.assertIn(part, got["evidence"]["results"][0]["partial"])
        self.assertEqual(len([c for c in self.crm.calls if c.endswith("/task/")]), 1)  # No extra pulls.
        self.assertNotIn('"rows"', str(self.complete.call_args_list))

    def test_an_ambiguous_record_gets_one_question_and_resumes(self):
        self.connect()
        self.sold = mine(sale(1, True, zip=""))
        self.crm.records[example.ident(2)] = Crm.place(2, "Cary", "27511")
        self.crm.lists["task"] = tasks(2, 1)
        self.script = [(self.SOLD,), self.ask(), self.fetch(), ("I couldn't tell which record.",),
                       ("I couldn't tell which record.",), ("Done.",)]
        done = self.drain(self.start())
        text = self.deliver(done)
        self.assertEqual(text.count("?"), 1, text)
        self.assertIn("Raleigh", text)
        self.assertIn("Cary", text)
        self.assertNotIn(example.ident(2), text)
        goal = self.row(done)["payload"]["objective"]
        self.assertEqual(goal["awaiting"], "record")
        self.assertEqual(self.stored(done)["evidence"]["verified"], 0)

        stranger, = self.send("The Cary one.", operator="someone-else")
        self.assertNotIn("clarification_of", stranger["payload"])
        self.change(stranger, status="cancelled")
        self.script = [self.ask(), self.fetch(target=example.ident(2)),
                       (json.dumps({"results": [claim("One task is open.", "tasks open: 1")]}),), ("Done.",)]
        again, = self.send("The Cary one.")
        self.assertEqual(again["payload"]["clarification_of"], str(done["id"]))
        final = self.drain(again)
        self.assertIn("1 of 2 tasks is open.", self.deliver(final))
        self.assertEqual(self.stored(final)["status"], "done")
        self.assertEqual(self.reads, ["sold-properties"])  # The saved rows were reused.

    def test_a_fixed_read_follows_the_chosen_record(self):
        self.connect()
        self.sold = mine(sale(1, True, zip=""))
        self.crm.records[example.ident(2)] = Crm.place(2, "Cary", "27511")
        self.crm.lists["task"] = tasks(2, 1)
        fixed = self.ask("datasift_account", action="record-tasks", args={"record": A})
        self.script = [(self.SOLD,), fixed, ("Done.",)]
        done = self.drain(self.start())
        self.assertIn("Cary", self.deliver(done))
        self.script = [fixed, ("Done.",)]
        again, = self.send("2")
        final = self.drain(again)
        self.assertEqual(self.stored(final)["status"], "done", self.stored(final))
        child, = [r for r in bus._mem_tasks if str(r["parent_task_id"]) == str(again["id"])]
        self.assertEqual(child["payload"]["args"]["args"]["record"], example.ident(2))

    def test_a_record_lookup_respects_coverage(self):
        self.connect()
        ask = (use("delegate", teammate="diggs", tool="datasift_record_lookup", request=f"Audit {A}",
                   inputs={"address": A}, expected="Findings."),)
        self.crm.lists["task"] = [{**t, "completed": None} for t in tasks(150)]
        self.script = [(self.SOLD,), ask, ("Done.",)]
        done = self.drain(self.start(OVERLAP + " Send those to Diggs to audit."))
        got = self.stored(done, "handoff:diggs")
        self.assertEqual(got["status"], "done", got)
        self.assertIn("At least 100", got["text"])
        self.assertIn("50", got["evidence"]["results"][0]["limit"])

    def test_a_record_lookup_reads_the_details_it_drops(self):
        self.connect()
        binding = binding_for()
        absence = json.dumps({"results": [claim("No follow up in the activity log.",
                                                "no follow up in the activity log", "datasift_record_lookup")]})

        def judged(event, keep=True):
            self.crm.lists["logs"] = [{"timestamp": WHEN, **event}]
            uid = example.ident(1)
            payload = {"tool": "datasift_record_lookup"}

            def run():
                origin.client()().record_log(uid, limit=25)
                return {"ok": True, "facts": {"found": True, "uuid": uid, "address": A, "recent_activity": [
                    {"timestamp": WHEN, "event_type": event["event_type"]}]}}
            came = origin.read(payload, run)
            if not keep:
                came["origin"]["parts"]["logs"].pop("rows")
            finding = {"kind": "skill_job", "tool": "datasift_record_lookup", "inputs": {"address": A}, **came}
            checked = outcomes._tool_checks(binding, finding, {})
            return evidence.assess(binding, {"report": absence, **checked}, **outcomes._reading(binding))["status"]

        quiet = {"event_type": "property.tags.added"}
        moved = {"event_type": "property.updated", "payload": {"property": {"predictivecall_attempts": [None, 1]}}}
        self.assertEqual(judged(quiet), "done")
        self.assertEqual(judged(quiet, keep=False), "done")
        self.assertNotEqual(judged(moved), "done")
        self.assertNotEqual(judged(moved, keep=False), "done")

    def test_an_account_conflict_stops_without_disclosing(self):
        self.connect(account_id="acct-1")
        self.crm.lists["message"] = [{"message": "No callback about SECRETWORD.", "account_id": "acct-2",
                                      "uuid": example.ident(77)}]
        done = self.audit(entry(quote="SECRETWORD", finding="No callback about SECRETWORD."),
                          action="record-notes")
        text = self.deliver(done)
        got = self.stored(done)
        self.assertEqual((got["status"], got["evidence"]["withheld"]), ("blocked", True))
        self.assertIn("account", text)
        self.assertNotIn("?", text)
        kept = json.dumps([r.get("result") for r in bus._mem_tasks], default=str)
        for leak in ("SECRETWORD", "acct-2", example.ident(77)):
            self.assertNotIn(leak, text)
            self.assertNotIn(leak, kept)
        self.assertNotIn("acct-2", str(self.complete.call_args_list))
        # Saying so in chat grants nothing.
        reply, = self.send("Yes, that account is mine, show it.")
        self.assertNotIn("clarification_of", reply["payload"])

    def test_a_changed_connection_is_caught_at_each_step(self):
        self.connect()
        self.crm.lists["message"] = [{"message": "No callback about SECRETWORD."}]
        done = self.audit(entry(), action="record-notes")
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-two"}):
            text = self.deliver(done)
        self.assertNotIn("SECRETWORD", text)
        self.assertNotIn("SECRETWORD", json.dumps(self.row(done)["result"], default=str))
        self.assertTrue(self.row(done)["result"]["evidence"]["withheld"])
        self.files.assert_not_called()

    def test_a_connection_changed_before_the_handoff_runs_reads_nothing(self):
        self.connect()
        self.script = [(self.SOLD,), self.ask(), ("Done.",)]
        task = self.start()
        for _ in range(3):
            self.handle()
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-two"}):
            self.handle("roma")
            done = self.drain(task)
        self.assertEqual(self.crm.calls, [])
        self.assertTrue(done["result"]["evidence"]["withheld"])
        self.assertNotIn("investor sale", done["result"]["text"])

    def test_side_paths_keep_the_same_owner(self):
        self.connect()
        self.crm.lists["message"] = [{"message": "No callback about SECRETWORD."}]
        done = self.audit(entry(), action="record-notes")
        self.assertIn("SECRETWORD", self.deliver(done))
        again, = self.send("Repeat that.")
        self.assertIn("SECRETWORD", self.deliver(self.drain(again)))
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-two"}):
            third, = self.send("Repeat that.")
            self.assertNotIn("SECRETWORD", self.deliver(self.drain(third)))
            self.complete.reset_mock()
            self.script = [("Nothing to add.",)]
            later, = self.send("What did that audit say?")
            self.drain(later)
            self.assertNotIn("SECRETWORD", str(self.complete.call_args_list))

    def test_files_and_handoffs_follow_the_owner(self):
        self.connect()
        attached = {"name": "a.csv", "content": "SECRETWORD"}

        def parked():
            self.script = [(self.SOLD,), ("Done.",)]
            task = self.start(OVERLAP)
            self.handle()
            self.handle()
            child, = [r for r in bus._mem_tasks if str(r["parent_task_id"]) == str(task["id"])]
            self.change(child, result={**child["result"], "files": [attached]})
            return task, self.row(child)

        task, _ = parked()
        done = self.drain(task)
        self.assertIn(attached, done["result"]["files"])
        self.deliver(done)
        task, child = parked()
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-two"}):
            failed = {**child, "status": "failed", "result": {}, "error": "SECRETWORD"}
            self.assertNotIn("SECRETWORD", str(lifecycle._finding(failed, self.row(task)["payload"])))
            # A correction that dropped the tracked outcomes still checks what it kept.
            kept = objectives.Assignment({"text": "Sort those by date.", "operator_id": "op",
                                          "checkpoint": {"seal": child["payload"]["seal"]}})
            self.assertTrue(kept.finish("Sorted.", [])[1]["withheld"])
            done = self.drain(task)
            self.assertTrue(done["result"]["evidence"]["withheld"])
            self.assertFalse(done["result"].get("files"))
            self.deliver(done)
        self.script = [(self.SOLD,), (use("hand_off", teammate="quinn", request="Look at SECRETWORD."),),
                       ("Passing it on.",)]
        self.deliver(self.drain(self.start(OVERLAP)))
        handed, = [r for r in bus._mem_tasks if r["payload"].get("handed_off_by") == "atlas"]
        self.assertNotIn("bound", handed["payload"])
        self.assertTrue(handed["payload"]["seal"])
        self.complete.reset_mock()
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-two"}):
            self.handle("quinn")
        self.complete.assert_not_called()
        self.assertTrue(self.row(handed)["result"]["evidence"]["withheld"])

    def test_a_connection_changed_during_a_turn_withholds_it(self):
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-one"}):
            a = work(FOLLOW, mine(sale(1, True)))
            os.environ["DATASIFT_API_KEY"] = "offline-two"
            self.assertTrue(a.finish("", [])[1]["withheld"])

    def test_pages_the_client_fetched_are_assembled(self):
        self.connect()
        self.crm.lists["document"] = [{"uuid": f"d{i}", "name": f"File {i}.pdf"} for i in range(450)]
        done = self.audit(claim("There are 450 documents.", "File 3.pdf", "record-documents"),
                          action="record-documents")
        self.assertEqual(self.stored(done)["status"], "done", self.stored(done))
        self.assertIn("450 documents", done["result"]["text"])


class FollowUps(unittest.TestCase):
    """Answers built from protected results keep their owner through later turns, retries and delivery."""
    setup_replay, send, row, claim, handle, change = (
        Delivered.setup_replay, Delivered.send, Delivered.row, Delivered.claim, Delivered.handle, Delivered.change)
    setUp, connect, start, drain, deliver, audit = (
        Delivered.setUp, Delivered.connect, Delivered.start, Delivered.drain, Delivered.deliver, Delivered.audit)
    ask, fetch, SOLD = staticmethod(Delivered.ask), staticmethod(Delivered.fetch), Delivered.SOLD
    SECRET = "SECRETWORD"
    BUDGET = "DataSift api API hourly budget reached."

    def protected(self):
        self.connect()
        self.crm.lists["message"] = [{"message": f"No callback about {self.SECRET}."}]
        first = self.audit(entry(), action="record-notes")
        self.assertIn(self.SECRET, self.deliver(first))
        self.owner_scope = origin.held_by(first["result"])
        self.assertTrue(self.owner_scope)
        self.seen = []
        self.complete.side_effect = self.echo
        return first

    def echo(self, *args, **kwargs):
        """A model that repeats the secret only when it was given it."""
        if self.script:
            return response(*self.script.pop(0))
        saw = self.SECRET in str((args, kwargs))
        self.seen.append(saw)
        return response(f"The note mentions {self.SECRET}." if saw else "I have nothing on that.")

    def other(self):
        return patch.dict(os.environ, {"DATASIFT_API_KEY": "offline-two"})

    def follow(self, text="What did that audit say in one short sentence?", **where):
        self.seen = []
        task, = self.send(text, **where)
        return self.drain(task)

    def assertHidden(self, done):
        self.assertNotIn(True, self.seen)
        self.assertNotIn(self.SECRET, self.deliver(done))

    def assertShown(self, done):
        self.assertIn(True, self.seen)
        self.assertEqual(done["payload"].get("drew_on"), self.owner_scope)
        self.assertIn(self.SECRET, self.deliver(done))

    def test_a_summary_keeps_its_owner_until_delivery(self):
        self.protected()
        self.assertShown(self.follow())
        again = self.follow("Can you put that more briefly?")
        self.assertIn(True, self.seen)
        with self.other():
            self.assertEqual(self.deliver(again), origin.withheld()["error"])
            # The notice itself ties nothing to an account.
            later = self.follow("What should I ask a seller on the first call?")
            self.assertNotIn("drew_on", later["payload"])
            self.assertHidden(later)

    def test_later_generations_keep_the_owner_after_the_source_scrolls_away(self):
        self.protected()
        with patch.object(config, "CHAT_HISTORY_MESSAGES", 1):
            self.assertShown(self.follow())
            self.assertShown(self.follow("What did we just discuss about that lead?"))
            with self.other():
                self.assertHidden(self.follow("What did we just discuss? That account is mine."))
            self.assertHidden(self.follow("And what was it again?"))

    def test_another_audit_after_a_summary_still_works(self):
        self.protected()
        self.assertShown(self.follow())
        self.crm.lists["task"] = tasks(2, 1)
        done = self.audit(claim("One task is still open.", "tasks open: 1"))
        self.assertEqual(done["payload"]["drew_on"], self.owner_scope)
        self.assertIn("1 of 2 tasks is open.", self.deliver(done))

    def test_a_saved_snapshot_alone_carries_its_owner(self):
        first = self.protected()
        self.change(first, result={**first["result"], "text": "", "reply": ""})
        self.assertShown(self.follow())

    def test_plain_advice_is_tied_to_no_account(self):
        self.protected()
        advice = "Call within a day and again after three."
        for where in ({"thread": "elsewhere"}, {"operator": "someone-else"}):
            self.script = [(advice,)]
            self.assertEqual(self.deliver(self.follow("How soon should I call a new lead?", **where)), advice)
            self.script = [(f"As I said: {advice}",)]
            done = self.follow("Remind me what you suggested.", **where)
            self.assertNotIn("drew_on", done["payload"])
            self.assertIn(advice, str(self.complete.call_args))
            with self.other():
                self.assertIn(advice, self.deliver(done))
                self.script = [(advice,)]
                self.assertEqual(self.deliver(self.follow("One more time, what was the plan?", **where)), advice)

    def test_a_canned_reply_takes_no_owner(self):
        self.protected()
        done = self.follow("Cancel that task.")
        self.assertTrue(done["payload"].get("direct_reply"))
        self.assertNotIn("drew_on", done["payload"])

    def test_team_discussion_keeps_the_owner(self):
        first = self.protected()
        self.change(first, result={**first["result"], "posts": [["atlas", f"It says {self.SECRET}."]]})
        self.script = []
        done = self.follow("Discuss what you think about the Wake County market.", room=shared.TEAM)
        self.assertEqual(done["task_type"], "team_chat")
        self.assertShown(done)
        with self.other(), patch.object(config, "CHAT_HISTORY_MESSAGES", 1):
            self.assertHidden(self.follow("Discuss what you think we should do next.", room=shared.TEAM))

    def park(self, text="Have Roma review that note."):
        self.script = [self.ask("analysis", f"Weigh the note about {self.SECRET}.")]
        task, = self.send(text)
        self.assertEqual(self.handle()["status"], "waiting")
        child, = [r for r in bus._mem_tasks if str(r["parent_task_id"]) == str(task["id"])]
        self.assertEqual(child["payload"]["drew_on"], self.owner_scope)
        return task, self.row(child)

    def test_delegated_and_resumed_work_keeps_the_owner(self):
        self.protected()
        task, _ = self.park()
        self.seen = []
        self.assertShown(self.drain(task))
        task, child = self.park("Have Roma check that note once more for me.")
        self.complete.reset_mock()
        self.seen = []
        with self.other():
            self.assertHidden(self.drain(task))
        self.complete.assert_not_called()
        self.assertTrue(self.row(child)["result"]["evidence"]["withheld"])

    def test_a_brief_written_before_a_switch_is_not_posted(self):
        self.protected()
        task, = self.send("What would Roma make of that note?")
        claimed = self.claim()
        data = lifecycle.start(claimed)
        job = jobs.analysis("roma", "Weigh it.", {}, "Findings.")
        self.post.reset_mock()
        with self.other():
            lifecycle.save(claimed, data, runner.RunResult(text="", reply=f"Checking {self.SECRET}.",
                                                           children=[job], checkpoint={"prompt": "{}"}))
            self.post.assert_not_called()
            self.seen = []
            self.assertHidden(self.drain(task))

    def test_work_in_progress_carries_its_owner(self):
        self.protected()
        task, _ = self.park("Have Roma review that note.")
        self.change(self.row(bus._mem_tasks[0]), status="cancelled")
        def aside(text):
            side, = self.send(text)
            claimed = self.claim()
            self.assertEqual(claimed["id"], side["id"])
            lifecycle.save(claimed, lifecycle.start(claimed), runner.RunResult(text="Something is running."))
            return self.row(side)

        done = aside("Is there anything worth knowing here?")
        self.assertEqual(done["payload"].get("drew_on"), self.owner_scope)
        with self.other():
            self.assertEqual(self.deliver(done), origin.withheld()["error"])
            self.assertNotIn("drew_on", aside("Anything else I should know?")["payload"])
        self.assertEqual(self.row(task)["status"], "waiting")

    def test_retries_keep_the_owner(self):
        self.protected()
        # A lost worker: the retry rebuilds its context and takes the owner again.
        task, = self.send("What did that audit say?")
        lifecycle.start(self.claim())
        self.change(task, claimed_at=bus._now(-100))
        lifecycle.recover()
        done = self.drain(task)
        self.assertEqual(done["payload"]["drew_on"], self.owner_scope)
        # A delivery that has to be tried again.
        self.post.return_value = None
        self.assertFalse(dispatcher.deliver(done))
        self.post.return_value = "post-id"
        self.change(done, available_at=bus._now(-1))
        with self.other():
            self.assertNotIn(self.SECRET, self.deliver(done))

    def test_a_queued_retry_keeps_the_owner(self):
        self.protected()
        budget = RateBudget(per_minute=120, per_hour=5000, hour_soft_limit=10, use_state=False)
        for question, moved in (("What did that audit say?", False), ("What else was in that note?", True)):
            self.script = [(self.BUDGET,)]
            self.deliver(self.follow(question))
            queued, = rate_queue.list_queue()
            self.assertEqual(queued["payload"]["drew_on"], self.owner_scope)
            retry, = rate_queue.drain(budget=budget)
            self.seen = []
            if moved:
                with self.other():
                    self.assertHidden(self.drain(retry))
            else:
                self.assertShown(self.drain(retry))

    def test_a_failed_turn_keeps_the_owner(self):
        self.protected()
        task, = self.send("What did that audit say?")
        claimed = self.claim()
        lifecycle.failed(claimed, "It stopped.", started=lifecycle.start(claimed))
        self.assertEqual(self.row(task)["payload"]["drew_on"], self.owner_scope)

    def hand_over(self):
        self.script = [(use("hand_off", teammate="quinn", request=f"Look into {self.SECRET}."),), ("Passing it on.",)]
        self.deliver(self.follow("Hand this to Quinn."))
        handed, = [r for r in bus._mem_tasks if r["payload"].get("handed_off_by") == "atlas"]
        self.assertEqual(handed["payload"]["drew_on"], self.owner_scope)
        return handed

    def test_a_handoff_from_a_follow_up_keeps_the_owner(self):
        self.protected()
        handed = self.hand_over()
        budget = RateBudget(per_minute=120, per_hour=5000, hour_soft_limit=10, use_state=False)
        self.script = [(self.BUDGET,)]
        self.deliver(self.drain(handed))
        with self.other(), patch.object(rate_queue.chat, "post"):
            update, = rate_queue.hourly_update(datetime(2026, 12, 19, 15, 1, tzinfo=timezone.utc), budget=budget)
            self.assertNotIn(self.SECRET, update["text"])
            retry, = rate_queue.drain(budget=budget)
            self.complete.reset_mock()
            self.seen = []
            self.assertHidden(self.drain(retry))
            self.complete.assert_not_called()
            self.assertHidden(self.follow("Run that again."))
            self.assertHidden(self.follow("What did we just discuss?"))

    def test_copies_of_a_handed_off_request_keep_the_owner(self):
        self.protected()
        handed = self.hand_over()
        fixed, = self.send("Actually use Wake County instead.")
        self.assertIn(self.SECRET, fixed["payload"]["original"])
        self.assertEqual(fixed["payload"]["drew_on"], self.owner_scope)
        self.assertEqual(self.row(handed)["status"], "superseded")
        self.seen = []
        self.assertShown(self.drain(fixed))
        again, = self.send("Run that again.")
        self.assertEqual(again["payload"]["drew_on"], self.owner_scope)
        self.complete.reset_mock()
        with self.other():
            self.seen = []
            self.assertHidden(self.drain(again))
            self.complete.assert_not_called()
            self.assertHidden(self.follow("What did we just discuss?"))

    def test_an_answer_to_a_question_keeps_the_owner(self):
        self.protected()
        task, = self.send("Show me the most common list combinations on my records in Wake County.")
        goal = {**objectives.contract(task["payload"]["text"]), "status": "blocked", "awaiting": "state",
                "plan": f"Start from {self.SECRET}."}
        goal["required_data"] = goal["required_data"] or ["records"]
        self.change(task, payload={**task["payload"], "objective": goal, "drew_on": self.owner_scope})
        bus.complete(task["id"], {"reply": "Which state?"})
        again, = self.send("Florida.")
        self.assertEqual(again["payload"]["clarification_of"], str(task["id"]))
        self.assertEqual(again["payload"]["drew_on"], self.owner_scope)
        self.complete.reset_mock()
        with self.other():
            self.seen = []
            self.assertHidden(self.drain(again))
        self.complete.assert_not_called()

    def test_queued_speech_is_checked_before_it_plays(self):
        self.protected()
        link = rooms.join("voice-room", "atlas", shared.CHANNEL, "op")
        done = self.follow(link=link)
        self.assertEqual(done["payload"]["drew_on"], self.owner_scope)
        self.assertTrue(dispatcher.deliver(done))
        with self.other():
            audio = rooms.beat(link)["playing"]
        self.assertNotIn(self.SECRET, audio["text"])


if __name__ == "__main__":
    unittest.main()
