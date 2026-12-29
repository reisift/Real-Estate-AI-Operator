"""Offline data, calculation and authorization checks. Only the HTTP transport is simulated here."""
from __future__ import annotations

import csv
import io
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch("dotenv.load_dotenv", return_value=False):
    from app import calculations, config, datasets, jobs, objectives, runner, skills, speech
    from app.registry import load_agents
import starter_team  # noqa: E402


DUVAL = (
    "Um, so yeah, just ask Roma for a list of addresses across the whole lead management board on any phase. "
    "And once you get back those addresses, if an address is in Duval County, which would be like Jacksonville, "
    "Florida, I want you to get the ZIP code from it, and then I want you to search the ZIP codes In, uh, "
    "Duval County, uh, from sold properties, once... So search the sold properties in Duval County, look at "
    "the investor transactions over the last six months, and see, uh, if you rank them by the total amount "
    "of investor transactions, w- where does the ZIP code in the records on our leads fall, at which number "
    "of- Of, of, uh, which ranking do they fall?"
)
BOARD = {"source": "board", "args": {"board": "Lead Management"}}
SOLD = {"source": "sold-zips", "args": {"county": "Duval", "state": "FL", "last_months": 6}}
JOIN = {"dataset": "board", "join": "sold-zips", "on": "zip", "rank_by": "investor_transactions"}
PRIVATE = {"teammate": "roma", "tool": "read_objective",
           "request": "Retrieve all addresses and ZIPs across every phase of the Lead Management board.",
           "inputs": BOARD["args"], "expected": "One row per property with address, county, state, ZIP, phases and gaps."}


def ident(n):
    return str(uuid.UUID(int=n))


def property_row(n, code="32201", county="Duval County", state="FL"):
    return {"uuid": ident(n), "status": {"title": "New"},
            "address": {"street": f"{n} Fixture Lane", "city": "Jacksonville",
                        "county": county, "state": state, "postal_code": code},
            "owner": {"first_name": "PRIVATE-OWNER", "address": {"county": "Duval", "postal_code": "32201"}}}


def library(agent):
    return skills._load_module(agent.skills_dir / "datasift-account" / "scripts" / "account_ops.py")._library()


def setUpModule():
    starter_team.use()


class AccountFixture:
    """Different rankings in each product. 39 ZIPs; first page of 7; tied second place."""

    def __init__(self):
        self.counts = {str(32200 + n): 40 - n for n in range(1, 40)}
        self.counts["32203"] = self.counts["32202"]
        self.dates = [f"2026-{m:02d}-01" for m in range(3, 11)]
        self.phases = [{"uuid": ident(100 + i), "title": f"Phase {i}"} for i in range(10)]
        self.board = {"title": "Lead Management", "uuid": ident(99)}
        self.properties = [
            property_row(1, "32239"), property_row(2, "32202-1111"), property_row(3, "32203"),
            property_row(4, "32201", "Clay"), property_row(5, "32201", "Duval", "TX"),
        ]
        self.cards = {0: [{"uuid": ident(1000 + i), "prop": p} for i, p in enumerate(self.properties)],
                      1: [{"uuid": ident(2000), "prop": self.properties[1]}],
                      9: [{"uuid": ident(3000), "prop_uuid": ident(777)}]}
        self.calls = []
        self.conversions = []
        self.discrepancy = 0
        self.omit_page = False
        self.extra = {}  # path suffix → response or callable(path, params)
        # SiftMap autocomplete hits by search text. Address hits carry owners and must be dropped.
        self.places = {
            "32209": [{"searchType": "zip", "zip": "32209", "state": "FL",
                       "counties": [{"fips": "12031", "county_name": "Duval"}]},
                      {"searchType": "address", "address": "32209 Elm", "state": "TX",
                       "owner": {"full_name": "PRIVATE-OWNER"}, "counties": [{"fips": "48061", "county_name": "Cameron"}]}],
            "72023": [{"searchType": "zip", "zip": "72023", "state": "AR",
                       "counties": [{"fips": "05119", "county_name": "Pulaski"}, {"fips": "05085", "county_name": "Lonoke"}]}],
            "Jacksonville": [{"searchType": "municipality", "municipality": "Jacksonville", "state": s,
                              "counties": [{"fips": f, "county_name": c}]}
                             for s, f, c in (("FL", "12031", "Duval"), ("NC", "37133", "Onslow"))],
            "Jacksonville, FL": [{"searchType": "municipality", "municipality": "Jacksonville", "state": "FL",
                                  "counties": [{"fips": "12031", "county_name": "Duval"}]},
                                 {"searchType": "municipality", "municipality": "Jacksonville Beach", "state": "FL",
                                  "counties": [{"fips": "12031", "county_name": "Duval"}]}],
        }
        self.tasks = [
            {"uuid": ident(i), "title": title, "completed": done, "due_date": "2026-12-18"}
            for i, (title, done) in enumerate([("Visit", False), ("Call", True), ("Visit", False),
                                               ("Email", False), ("Call", False)], 1)
        ]

    def map(self, path, *, method="GET", body=None, params=None, **_):
        if path.endswith("/properties/search-autocomplete/"):
            return {"data": self.places.get(body["search"], [])}
        raise AssertionError(f"Unexpected SiftMap request: {method} {path}")

    def request(self, path, *, method="GET", params=None, body=None, method_override=None, **_):
        self.calls.append((path, params, body))
        for suffix, answer in self.extra.items():
            if path.split("?")[0].endswith(suffix):
                return answer(path, params) if callable(answer) else answer
        if path.endswith("/compile/"):
            return {"query": body["filters"]}
        if path.endswith("/property/") and method == "POST" and method_override == "GET":
            rows = self.properties[body["offset"]:body["offset"] + 2]
            return {"count": len(self.properties), "results": rows}
        if method != "GET":
            raise AssertionError(f"Unexpected request: {method} {path}")
        if path.endswith("/task/"):
            rows = self.tasks[params["offset"]:params["offset"] + 2]
            return {"count": len(self.tasks), "results": rows}
        if path.endswith(f"/filter-preset/{ident(888)}/"):
            return {"title": "Open", "uuid": ident(888), "filters": {"must": {"property_type": "clean"}}}
        if path.endswith("/list/"):
            return {"count": 1, "results": [{"uuid": ident(51), "title": "Probate"}]}
        if path.endswith("/system-list/"):
            return {"count": 1, "results": [{"uuid": ident(52), "title": "Absentee Owners"}]}
        if path.endswith("/tag/"):
            return {"count": 1, "results": [{"uuid": ident(53), "title": "Dead"}]}
        if path.endswith("/phone/tag/"):
            return {"count": 1, "results": [{"uuid": ident(54), "title": "Wife"}]}
        if path.endswith("/global-status/"):
            return {"count": 1, "results": [{"uuid": ident(50), "title": "New Lead"}]}
        if path.endswith("/siftline/board/"):
            return {"count": 1, "results": [self.board]}
        if path.endswith(f"/siftline/board/{ident(99)}/"):
            return {**self.board, "columns": self.phases}
        if path.endswith("/card/"):
            phase = uuid.UUID(path.split("/")[-3]).int - 100
            data = self.cards.get(phase, [])
            offset = params["offset"]
            rows = [] if self.omit_page and offset == 2 else data[offset:offset + 2]
            return {"count": len(data), "results": rows}
        if path.endswith(f"/property/{ident(777)}/"):
            return property_row(777)
        if path.endswith("/counties/"):
            return {"items": [{"name": "Duval", "code": "12031", "state": "FL"}]}
        if path.endswith("/paginated/"):
            start = params["offset"]
            rows = [{"property_fields": {"zip": z}, "metrics": {"num_investor_transactions": 200 - n}}
                    for z, n in self.counts.items()]
            return {"data": rows[start:start + 7], "total": len(rows)}
        if path.endswith("/back-testing/filters/"):
            return {"dates": self.dates[::-1]}
        if path.endswith("/back-testing/conversion/"):
            self.conversions.append(params)
            code = dict(params).get("zip_codes")
            value = self.counts[code] if code else sum(self.counts.values()) + self.discrepancy
            return {"selectedTotals": {"investorTransactions": value, "totalTransactions": value + 1000}}
        raise AssertionError(f"Not a fixture read: {method} {path}")


def check_private_reads(test, agent):
    """A private investigation reads the account and nothing else, for whichever employee does it."""
    assignment = objectives.Assignment({"text": PRIVATE["request"], "kind": "read_objective"})
    test.assertEqual({t.name for t in assignment.tools(agent, [])},
                     {"read_dataset", "datasift_reference", "analyze_data", "plan_reads"})
    payload = {"kind": "read_objective", "read_only": True, "text": PRIVATE["request"]}
    account = next((t for t in skills.tools_for(agent) if t.name == "datasift_account"), None)
    if account is None:
        # No shared reader (a new or specialist-only employee): every account read is refused.
        worker = dict(payload, owner="other", tool="datasift_account", skill="datasift-account",
                      args={"action": "lists"})
        test.assertFalse(jobs.run_skill_job(agent, worker)["ok"])
        job = datasets.branch(agent, BOARD, "Read the account.")
        test.assertFalse(datasets.read(agent, job["payload"])[0]["ok"])
        return
    for name in ("update_brain", "delegate", "hand_off", "web_search", "real_estate_comping"):
        test.assertTrue(runner._permission(skills.Tool(name, "", {}, Mock()), {}, payload, "Read it.", ""))
    for action in ("add-note", "map-detail", "api-call", "create-board", "skip-trace"):
        test.assertTrue(runner._permission(account, {"action": action}, payload, DUVAL, ""))
        test.assertTrue(runner._permission(account, {"action": action}, {"objective": objectives.contract(DUVAL)},
                                           DUVAL, ""))
        worker = dict(payload, owner="other", tool=account.name, skill=account.skill, args={"action": action})
        test.assertFalse(jobs.run_skill_job(agent, worker)["ok"])


class ObjectiveTests(unittest.TestCase):
    def setUp(self):
        self.agent = load_agents()["atlas"]
        self.lib = library(self.agent)
        self.fixture = AccountFixture()
        self.enterContext(patch.object(self.lib.Account, "request", side_effect=self.fixture.request))
        self.enterContext(patch.object(self.lib.Account, "_map", side_effect=self.fixture.map))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("httpx.Client.send", side_effect=AssertionError("unexpected network")))

    def read(self, request):
        job = datasets.branch(self.agent, request, "Read the account.")
        return datasets.read(self.agent, job["payload"])

    def test_mixed_voice_ask_and_guards(self):
        first = ('Yeah. Well, I asked you earlier. I said, "Can you, can you ask Roma to give you some '
                 'addresses, uh, gi- give you-- ask Roma to give you the list of addresses that are underneath '
                 'of our lead management board right now?" And then, um, I\'m curious if you can use those. '
                 'If the address is in Duval County I want you to check to see if the ZIP code is inside of '
                 'the top ZIP code that investor transactions are happening in from sold properties')
        delegate = skills.delegate_tool(self.agent, [])
        for text in (first, DUVAL):
            goal = objectives.contract(text)
            self.assertEqual(goal["required_data"], ["board", "sold-zips"])
            self.assertEqual(goal["helper"], "roma")
            self.assertEqual(goal["board"], "lead management")
            self.assertFalse(runner._permission(delegate, PRIVATE, {"voice": True}, text, ""))
        self.assertEqual(objectives.contract(DUVAL)["last_months"], 6)
        for text in ("Don't ask Roma to get addresses.", "What if I ask Roma to pull the board?",
                     "I have feedback", "How would you get all the cards?", "I'm curious about the board.",
                     "I have Roma on this board.", "Don't export addresses on the Intake board."):
            self.assertFalse(objectives.clear_request(text))
            self.assertTrue(runner._permission(delegate, PRIVATE, {}, text, ""))
        for text in ("Read every address on the Intake board.", "What are the addresses on our Intake board?",
                     "Get every address in every phase without opening details."):
            self.assertEqual(objectives.contract(text)["required_data"], ["board"])
        self.assertNotIn("board", objectives.contract("Check all cards on that board."))
        self.assertFalse(objectives.contract("Get the leads in the Hot phase of the Intake board.")["required_data"])
        preset_ask = (
            "Quinn, run a test on the account.\n\n"
            "Make a SiftMap preset for Fort Walton Beach Florida, absentee owners, 50% equity, and senior owners.\n\n"
            "Make a filter folder called Quinn Test. Create tags Quinn Test, SmartSkip Skipped, and DirectSkip Skipped.\n\n"
            "In that folder make these presets, all with the Quinn Test tag:\n"
            "- new records with no number and not skip traced\n"
            "Make a property status called Quinn."
        )
        self.assertNotIn("siftmap", objectives.contract(preset_ask)["required_data"])
        self.assertEqual(
            objectives.contract("In SiftMap, what's the median estimated value of absentee homes in 32210?")["required_data"],
            ["siftmap"],
        )
        self.assertIn("three twenty-two oh nine", speech.for_mouth("ZIP 32209 ranked 2."))
        self.assertIn("one hundred sixty-two thousand", speech.for_mouth("$162,000"))
        digit_request = ["Read ZIP codes one digit at a time."]
        self.assertEqual(speech.apply_feedback("ZIP 02108, $162,000.", digit_request), "ZIP zero two one zero eight, $162,000.")
        self.assertEqual(speech.apply_feedback("ZIP 02108", [*digit_request, "Group ZIPs."]), "ZIP 02108")

    def test_scoped_board_count_does_not_export_or_accept_extra_filters(self):
        self.fixture.properties[2]["address"]["state"] = "Florida"
        _, table = self.read(BOARD)
        text = "How many addresses on the Lead Management board are in Duval County, Florida?"
        goal = objectives.contract(text)
        assignment = objectives.Assignment({"text": text, "objective": goal, "datasets": [table]})
        self.assertIn("analyze_data: filter", assignment.gaps())
        where = {"county": "Duval County", "state": "Florida"}
        assignment.calculate({"dataset": "board", "where": {**where, "zip": "32201"}})
        self.assertTrue(assignment.gaps())
        assignment.calculate({"dataset": "board", "where": where, "include_rows": True})
        self.assertFalse(assignment.gaps())
        answer, proof, files = assignment.finish("There are 300.", assignment.gaps())
        self.assertTrue(proof["ok"])
        self.assertIn("4 matching unique properties", answer)
        self.assertFalse(files)
        table["scope"]["board"] = "Lead Management East"
        self.assertTrue(assignment.gaps())

    def test_only_a_matching_helper_and_requested_comparison_can_finish(self):
        proof, board = self.read(BOARD)
        _, sold = self.read(SOLD)
        _, market = self.read({"source": "market-zips", "args": {"county": "Duval", "state": "FL"}})
        received = {"kind": "read_objective", "agent": "roma", "request": "Check the board.", "ok": True,
                    "facts": {"datasets": [proof["facts"]]}}
        findings = {"board": received, "other": {**received, "request": "Check a preset.", "ok": False}}
        assignment = objectives.Assignment({"text": DUVAL, "objective": objectives.contract(DUVAL),
                                             "datasets": [board, sold, market], "findings": findings})
        assignment.plan(dict(objective="Compare with market context", required_data=["market-zips"],
                             completion_criteria="Also consult Market Finder."))
        assignment.calculate(JOIN)
        self.assertIn("the delegated finding", assignment.gaps())
        findings.pop("other")
        self.assertFalse(assignment.gaps())  # A third source needn't be a column in the join.
        assignment.calculate({**JOIN, "join": "market-zips"})
        self.assertTrue(assignment.gaps())
        assignment.calculate(JOIN)
        findings.clear()
        self.assertIn("verified findings from Roma", assignment.gaps())

    def test_grouping_and_rank_require_the_requested_subject(self):
        text = "Group all open tasks by title and rank by count."
        _, tasks = self.read({"source": "tasks", "args": {}})
        assignment = objectives.Assignment({"text": text, "objective": objectives.contract(text), "datasets": [tasks]})
        spec = {"dataset": "tasks", "where": {"completed": False}, "rank_by": "count"}
        assignment.calculate({**spec, "group_by": "due_date"})
        self.assertIn("group by title", assignment.gaps())
        assignment.calculate({**spec, "group_by": "title"})
        self.assertFalse(assignment.gaps())
        self.assertEqual(objectives.contract("Give me a breakdown by ZIP of our absentee list.")["base"], "records")
        text = "Rank our leads from a preset by ZIP against Duval County, FL investor activity from Sold Properties."
        goal = objectives.contract(text)
        self.assertEqual(goal["required_data"], ["preset-records", "sold-zips"])
        self.assertIn("join", goal["operations"])
        overlap = (
            "Take our records page and the system lists on those records. Cross-check Duval County "
            "sold properties for the last 6 months, rank the top zip codes, and compare distressor combinations."
        )
        asked = objectives.contract(overlap)
        self.assertIn("sold-properties", asked["required_data"])
        self.assertTrue(asked.get("details"))

    def test_county_totals_distinct_sources_and_same_month_window(self):
        evidence, sold = self.read(SOLD)
        self.assertTrue(evidence["ok"], evidence)
        self.assertEqual(sold["scope"]["investor_transactions"], 781)
        self.assertEqual(len(self.fixture.conversions), 40)
        self.assertEqual(sold["scope"]["last_months"], 6)
        for query in self.fixture.conversions:
            self.assertEqual([v for k, v in query if k == "dates"], self.fixture.dates[-6:])
            self.assertIn(("counties", "12031"), query)
            self.assertIn(("product_type", "INVESTOR"), query)
        _, market = self.read({"source": "market-zips", "args": {"county": "Duval County", "state": "fl"}})
        by = {"rank_by": "investor_transactions"}
        a, sold_rows = calculations.analyze([sold], dict(dataset="sold-zips", **by))
        b, market_rows = calculations.analyze([market], dict(dataset="market-zips", **by))
        self.assertEqual(a["ranked_against"], b["ranked_against"])
        self.assertEqual(b["ranked_against"], 39)
        self.assertEqual([r["rank"] for r in sold_rows[:4]], [1, 2, 2, 4])
        self.assertEqual((sold_rows[0]["zip"], market_rows[0]["zip"]), ("32201", "32239"))
        limited, trimmed = calculations.analyze([sold], dict(dataset="sold-zips", limit=2, **by))
        self.assertEqual((limited["ranked_against"], limited["output_rows"], len(trimmed)), (39, 2, 2))
        self.assertNotIn("rows", evidence["facts"])
        self.assertEqual(len(evidence["facts"]["preview_only"]), 3)

    def test_no_rank_for_disagreeing_totals_or_missing_month(self):
        self.fixture.discrepancy = 1
        result, table = self.read(SOLD)
        self.assertIsNotNone(table)
        self.assertIn("differ from county total", table["scope"].get("note", ""))
        self.assertEqual(table["scope"]["zip_sum"], 781)
        self.fixture.dates.remove("2026-08-01")
        self.fixture.conversions.clear()
        result, table = self.read(SOLD)
        self.assertIn("missing a month", result["error"])
        self.assertFalse(self.fixture.conversions)
        with patch.object(self.lib.Account, "_finder_places", return_value=([{"name": "32201"}] * 2, 2)):
            result, _ = self.read(SOLD)
            self.assertIn("unique", result["error"])

    def test_sale_extracts_nested_is_active_distressors(self):
        sale = datasets._sale(self.lib, {
            "transaction_id": "t1", "dataflik_id": 1, "property_address": "10 Oak St",
            "property_city": "Jacksonville", "state": "FL", "property_zip": "32218",
            "county": "Duval",
            "distressor_data": {
                "is_final_judgment": {"is_active": True, "date_added": 1785801600000},
                "is_lis_pendens": {"is_active": True},
                "is_court_order": {"is_active": False},
            },
        })
        self.assertEqual(sale["distressor_count"], 2)
        self.assertIn("Lis pendens", sale["distressors"])

    def test_board_sparse_cards_and_per_record_exceptions(self):
        self.fixture.cards[4] = [
            {"uuid": ident(4100), "prop": property_row(11, "32209", None)},
            {"uuid": ident(4101), "prop": property_row(12, "")},
            {"uuid": ident(4102), "prop": property_row(13, "99999")},
            {"uuid": ident(4103), "prop": {"uuid": ident(14), "address": "14 String Lane"}},
        ]
        real_read = self.lib.Account.record

        def record(account, key):
            if key == ident(777):
                return real_read(account, key)
            return {"uuid": key}

        with patch.object(self.lib.Account, "record", record):
            proof, board = self.read(BOARD)
        self.assertTrue(proof["ok"], proof)
        self.assertNotIn("PRIVATE-OWNER", str(board))
        self.assertIn("14 String Lane", str(board))
        self.assertEqual(board["coverage"]["duplicates"], 1)
        self.assertEqual(board["coverage"]["phases_checked"], 10)
        self.assertEqual(board["coverage"]["pages"], 13)
        # The card with ZIP 32209 and no county gets Duval from the ZIP lookup; the one without a ZIP stays blank.
        self.assertEqual(board["coverage"]["missing"]["county"], 1)
        self.assertEqual(board["coverage"]["county_from_zip"], 1)
        filled = next(r for r in board["rows"] if r.get("county_source"))
        self.assertEqual((filled["zip"], filled["county"], filled["county_fips"]), ("32209", "Duval", "12031"))
        _, sold = self.read(SOLD)
        goal = objectives.contract(DUVAL.replace("ask Roma for", "get"))
        assignment = objectives.Assignment({"text": goal["objective"], "objective": goal, "datasets": [board, sold]})
        facts = assignment.calculate(dict(JOIN, where={"county": "Duval County"}))["verified"]
        # The ZIP lookup proved the 32209 card is in Duval, so it matches instead of being unknown.
        self.assertEqual(facts["matched"], 5)
        self.assertEqual(facts["unknown"], 1)
        self.assertEqual(facts["excluded"], 2)
        self.assertEqual(sum(facts["reasons"].values()), 3)
        self.assertFalse(assignment.gaps())
        answer, evidence, files = assignment.finish("All rows in the top three.", assignment.gaps())
        self.assertTrue(evidence["ok"])
        self.assertEqual(assignment.goal["status"], "partial")
        self.assertNotIn("All rows", answer)
        self.assertIn("Exceptions", answer)
        rows = list(csv.DictReader(io.StringIO(files[0]["content"])))
        self.assertEqual(len(rows), 8)
        self.assertEqual(sum(bool(r["reason"]) for r in rows), 3)
        self.assertFalse(any(r["rank"] for r in rows if r["reason"]))
        self.assertIn("Phase 0; Phase 1", files[0]["content"])
        self.assertNotIn("Clay", files[0]["content"])

    def test_missing_page_limits_and_ambiguous_titles_stop_completion(self):
        self.fixture.omit_page = True
        proof, board = self.read(BOARD)
        self.assertFalse(proof["ok"])
        self.assertEqual(board["coverage"]["phases_checked"], 9)
        self.assertIn("missing page", proof["error"])
        self.assertFalse(proof["facts"]["preview_only"])
        self.assertEqual(sum(p.endswith("/card/") and a["offset"] == 2 for p, a, _ in self.fixture.calls), 2)
        with self.assertRaises(ValueError):
            calculations.analyze([board, self.read(SOLD)[1]], JOIN)
        with patch.object(datasets, "MAX_ROWS", 2):
            proof, _ = self.read(BOARD)
            self.assertFalse(proof["ok"])
            self.assertIn("limit", proof["error"])
        with patch.object(self.lib.Account, "_all", return_value=[
            {"uuid": ident(81), "title": "Lead Management East"}, {"uuid": ident(82), "title": "Lead Management West"}
        ]):
            proof, _ = self.read(BOARD)
            self.assertIn("Which board", proof["error"])
        with patch.object(self.lib.Account, "_all", return_value=[self.fixture.board, self.fixture.board]):
            proof, _ = self.read(BOARD)
            self.assertIn("repeated board IDs", proof["error"])
        self.fixture.phases[3] = self.fixture.phases[0]
        proof, _ = self.read(BOARD)
        self.assertIn("phase list", proof["error"])

    def test_repeated_or_moving_pages_and_ignored_filters(self):
        first = (2, [{"uuid": "r", "address": {"street": "1 Test"}}])
        records = {"source": "records", "args": {"filters": {"property_type": "clean"}}}
        for last in (first, (3, first[1]), (2, []), (2, [{"address": "no id"}])):
            with patch.object(self.lib.Account, "_search", side_effect=[first, last, last]):
                proof, _ = self.read(records)
                self.assertFalse(proof["ok"], last)
        with patch.object(self.lib.Account, "_filtered", return_value=({"x": 1}, {"warning": "Dropped condition."})):
            proof, _ = self.read(records)
            self.assertFalse(proof["ok"])
        with patch.object(self.lib.Account, "request", side_effect=self.lib.CRMError("HTTP 403: PRIVATE-BODY")):
            proof, table = self.read(BOARD)
            self.assertIsNone(table)
            self.assertNotIn("PRIVATE-BODY", str(proof))

    def test_filter_group_rank_and_join_across_unrelated_reads(self):
        result, tasks = self.read({"source": "tasks", "args": {}})
        self.assertTrue(result["ok"])
        self.assertEqual(tasks["coverage"]["pages"], 3)
        facts, rows = calculations.analyze([tasks], {"dataset": "tasks", "where": {"completed": False},
                                                    "group_by": "title", "rank_by": "count"})
        self.assertEqual(facts["selected"], 4)
        self.assertEqual([r["rank"] for r in rows], [1, 2, 2])
        self.assertEqual(rows[0]["title"], "Visit")
        _, records = self.read({"source": "records", "args": {"filters": {"property_type": "clean"}}})
        _, preset = self.read({"source": "preset-records", "args": {"preset": ident(888)}})
        self.assertEqual(len(records["rows"]), len(preset["rows"]))
        facts, rows = calculations.analyze([records, preset], {"dataset": "records", "join": "preset-records",
                                                               "on": "record", "where": {"county": "Duval", "state": "FL"}})
        self.assertEqual(facts["matched"], 3)
        self.assertEqual(rows[0]["reference_address"], rows[0]["address"])
        self.assertIn("'=command", calculations.report([{"title": "=command"}], "tasks")["content"])

    def test_scope_requirements_cannot_be_erased_or_satisfied_with_a_sample(self):
        text = DUVAL.replace("ask Roma for", "get")
        goal = objectives.contract(text)
        _, board = self.read(BOARD)
        _, sold = self.read(SOLD)
        data = {"text": text, "objective": goal, "datasets": [board, sold]}
        assignment = objectives.Assignment(data)
        assignment.plan(dict(objective="List boards", required_data=["board"], completion_criteria="First page"))
        self.assertIn("sold-zips", assignment.goal["required_data"])
        self.assertIn("analyze_data: join", assignment.gaps())
        for bad in (dict(JOIN, group_by="zip"), dict(JOIN, descending="true"), dict(JOIN, on="city"),
                    dict(JOIN, dataset="another-thread"), dict(JOIN, rows=[])):
            with self.assertRaises(ValueError):
                assignment.calculate(bad)
        for key, value in (("county", "Clay"), ("state", "TX"), ("last_months", 3),
                           ("filters", {"in_my_records": True})):
            original = sold["scope"]
            sold["scope"] = {**original, key: value}
            assignment.calculate(JOIN)
            self.assertTrue(assignment.gaps(), key)
            sold["scope"] = original
        assignment.calculate(dict(JOIN, descending=False))
        self.assertTrue(assignment.gaps())
        assignment.calculate(dict(JOIN, where={"zip": "32201"}))
        self.assertTrue(assignment.gaps())
        assignment.calculate(JOIN)
        self.assertFalse(assignment.gaps())
        board["scope"]["board"] = "Rentals"
        self.assertTrue(assignment.gaps())
        assignment = objectives.Assignment({"text": text, "objective": goal, "findings": {
            "call": {"kind": "skill_job", "action": "column-cards", "ok": True, "agent": "atlas",
                     "facts": {"count": 120, "shown": 10}},
        }})
        self.assertIn("complete board data", assignment.gaps())

    def test_private_scopes_rechecked_for_all_employees(self):
        for agent in load_agents().values():
            check_private_reads(self, agent)
        self.assertFalse(self.fixture.calls)
        for bad in (
            {"source": "tasks", "args": {"commit": True}}, {"source": "api-call", "args": {"method": "GET"}},
            {"source": "records", "args": {"filters": {}}}, {"source": "board", "args": {"board": "A", "limit": 5}},
            {"source": "sold-zips", "args": {**SOLD["args"], "months": ["2026-09"]}},
        ):
            with self.assertRaises(ValueError):
                datasets.validate(bad)
        with patch.object(skills, "tools_for", return_value=[]):
            self.assertFalse(self.read(BOARD)[0]["ok"])
        with patch.object(config, "MAX_HOPS", 1):
            self.assertTrue(runner._permission(skills.Tool("read_dataset", "", {}, Mock()), BOARD,
                                               {"kind": "read_objective", "hop": 1}, DUVAL, ""))

    def test_records_any_column_average_lists_comparisons_and_breakdowns(self):
        for row, (lists, tags, hot) in zip(self.fixture.properties, [(3, 1, 5), (1, 0, 2), (2, 2, 5), (0, 0, 0), (4, 1, 3)],
                                           strict=True):
            row.update(list_count=lists, tag_count=tags, hotness=hot, skiptraced=lists > 1,
                       tasks={"total": 2, "complete": 1, "incomplete": 1},
                       phone={"number": "8655550100", "status": "active", "tag_count": 0})
        proof, records = self.read({"source": "records", "args": {"filters": {"property_type": "clean"}}})
        self.assertTrue(proof["ok"], proof)
        columns = proof["facts"]["columns"]
        self.assertEqual(columns["list_count"], "number 5/5")
        self.assertEqual(columns["skiptraced"], "yes/no 5/5")
        self.assertEqual(columns["tasks_incomplete"], "number 5/5")
        self.assertNotIn("8655550100", str(records))
        self.assertNotIn("PRIVATE-OWNER", str(records))

        text = "Filter my records to Duval County and tell me the average number of lists per property."
        goal = objectives.contract(text)
        self.assertEqual(goal["required_data"], ["records"])
        self.assertIn("aggregate", goal["operations"])
        assignment = objectives.Assignment({"text": text, "objective": goal, "datasets": [records]})
        self.assertIn("analyze_data: aggregate", assignment.gaps())
        assignment.calculate({"dataset": "records", "where": {"county": "Duval"},
                              "metrics": [{"op": "avg", "field": "list_count"}, {"op": "max", "field": "hotness"},
                                          {"op": "share", "field": "skiptraced"}]})
        metrics = assignment.calculation["metrics"]
        self.assertEqual(metrics["avg_list_count"]["value"], 2.5)
        self.assertEqual(metrics["max_hotness"]["value"], 5)
        self.assertEqual(metrics["share_skiptraced"]["value"], 75.0)
        self.assertFalse(assignment.gaps())
        answer, evidence, files = assignment.finish("Probably around 3.", [])
        self.assertTrue(evidence["ok"])
        self.assertIn("4 matching properties", answer)
        self.assertIn("average list count: 2.5", answer)
        self.assertNotIn("around 3", answer)
        self.assertEqual(assignment.goal["status"], "verified")
        self.assertFalse(files)

        facts, rows = calculations.analyze([records], {
            "dataset": "records", "group_by": "county", "metrics": [{"op": "avg", "field": "hotness"}],
            "rank_by": "avg_hotness"})
        self.assertEqual([(r["county"], r["avg_hotness"], r["rank"]) for r in rows], [("Duval", 3.75, 1), ("Clay", 0, 2)])
        self.assertIn("2 groups by county", calculations.summary(facts, "properties"))
        facts, _ = calculations.analyze([records], {"dataset": "records",
                                                    "where": {"list_count": {"gte": 2}, "hotness": {"between": [3, 5]}}})
        self.assertEqual((facts["selected"], facts["excluded"]), (3, 2))
        records["rows"][1]["list_count"] = None
        facts, rows = calculations.analyze([records], {"dataset": "records", "where": {"list_count": {"gt": 0}}})
        self.assertEqual((facts["selected"], facts["unknown"]), (3, 1))
        self.assertEqual(rows[-1]["reason"], "Unverified list_count")
        facts, _ = calculations.analyze([records], {"dataset": "records", "metrics": [{"op": "avg", "field": "list_count"}]})
        self.assertEqual(facts["metrics"]["avg_list_count"], {"value": 2.25, "used": 4, "missing": 1, "invalid": 0})
        for bad in ({"metrics": [{"op": "avg", "field": "nope"}]}, {"metrics": [{"op": "mode", "field": "hotness"}]},
                    {"where": {"hotness": {"gt": "high"}}}, {"group_by": "zip:week"}, {"limit": 0}):
            with self.assertRaises(ValueError, msg=bad):
                calculations.analyze([records], {"dataset": "records", **bad})

    def test_full_details_and_custom_fields_typed_from_the_account_schema(self):
        option = ident(500)
        self.fixture.extra.update({
            "/custom-field/": {"results": [
                {"custom_field": {"label": "Motivation", "field_type": "select"}, "value": option},
                {"custom_field": {"label": "Asking Price", "field_type": "money"}, "value": "185,000"}]},
            "/custom-fields/": {"count": 2, "results": [
                {"id": 1, "label": "Motivation", "field_type": "select", "options": [{"uuid": option, "label": "High"}]},
                {"id": 2, "label": "Asking Price", "field_type": "money", "options": []}]},
        })
        for row in self.fixture.properties:
            self.fixture.extra[f"/property/{row['uuid']}/"] = {
                **row, "lists": ["Absentee Owners", "Tired Landlords"], "tags": ["Hot"], "bedrooms": 3,
                "estimate_value": "210000.00", "owner": {"first_name": "PRIVATE-OWNER", "age": 71, "deceased": False}}
        text = "What's the average asking price custom field across all my records?"
        goal = objectives.contract(text)
        self.assertTrue(goal["custom_fields"])
        _, plain = self.read({"source": "records", "args": {"filters": {"property_type": "clean"}}})
        self.assertIn("read the records with custom_fields: true",
                      objectives.Assignment({"text": text, "objective": goal, "datasets": [plain]}).gaps())
        proof, records = self.read({"source": "records", "args": {"filters": {"property_type": "clean"},
                                                                  "custom_fields": True}})
        self.assertTrue(proof["ok"], proof)
        row = records["rows"][0]
        self.assertEqual((row["custom.Motivation"], row["custom.Asking Price"]), ("High", 185000))
        self.assertEqual((row["lists"], row["lists_count"], row["owner_age"]), (["Absentee Owners", "Tired Landlords"], 2, 71))
        self.assertEqual(proof["facts"]["coverage"]["custom_fields"], {"Motivation": "select", "Asking Price": "money"})
        self.assertNotIn("PRIVATE-OWNER", str(records))
        assignment = objectives.Assignment({"text": text, "objective": goal, "datasets": [records]})
        assignment.calculate({"dataset": "records", "where": {"custom.Motivation": "high"},
                              "metrics": [{"op": "avg", "field": "custom.Asking Price"},
                                          {"op": "median", "field": "estimate_value"}]})
        self.assertFalse(assignment.gaps())
        self.assertIn("average Asking Price: 185,000", assignment.finish("", [])[0])
        _, rows = calculations.analyze([records], {"dataset": "records", "group_by": "lists"})
        self.assertEqual({r["lists"]: r["count"] for r in rows}, {"Absentee Owners": 5, "Tired Landlords": 5})
        with patch.object(datasets, "DETAIL_ROWS", 2):
            proof, _ = self.read({"source": "records", "args": {"filters": {"property_type": "clean"}, "details": True}})
            self.assertFalse(proof["ok"])
            self.assertIn("limited to 2 records", proof["error"])

    def test_sold_properties_rows_any_column_without_buyer_or_seller_names(self):
        def sale(n, code, amount, day, score, flags, mine):
            return {"transaction_id": n, "dataflik_id": 100 + n, "property_address": f"{n} Sold St",
                    "property_city": "Jacksonville", "state": "FL", "property_zip": code, "county": "Duval",
                    "sale_amount": amount, "sale_date": day, "investor_score": score, "is_in_my_records": mine,
                    "property_type_group": "single_family_residence", "distressor_data": flags,
                    "buyer_full_name": "PRIVATE-BUYER", "seller_full_name": "PRIVATE-SELLER",
                    "mailing_address": "PRIVATE-MAIL", "buyer_address": "PRIVATE-BUYER-ADDRESS"}
        sales = [sale(1, "32210", 150000, 20261005, 80, {"is_probate_properties": True, "is_eviction": True}, True),
                 sale(2, "32210", 250000, 20260915, 60, {}, False),
                 sale(3, "32211", 90000, 20260820, None, {"is_vacant_property": True}, False)]
        self.fixture.extra["/back-testing/properties/"] = lambda path, params: {"items": sales, "total": len(sales)}
        text = "In Sold Properties for Duval County, FL over the last 3 months, what's the average sale price by ZIP?"
        goal = objectives.contract(text)
        self.assertEqual(goal["required_data"], ["sold-properties"])
        self.assertEqual((goal["county"], goal["state"], goal["last_months"]), ("duval", "FL", 3))
        proof, table = self.read({"source": "sold-properties", "args": {"county": "Duval", "state": "FL", "last_months": 3}})
        self.assertTrue(proof["ok"], proof)
        self.assertNotIn("PRIVATE", str(table))
        first = table["rows"][0]
        self.assertEqual((first["sale_date"], first["distressors"], first["zip"]), ("2026-10-05", ["Probate", "Eviction"], "32210"))
        self.assertEqual(table["scope"]["months"], self.fixture.dates[-3:])
        assignment = objectives.Assignment({"text": text, "objective": goal, "datasets": [table]})
        assignment.calculate({"dataset": "sold-properties", "group_by": "zip",
                              "metrics": [{"op": "avg", "field": "sale_amount"}], "rank_by": "avg_sale_amount"})
        self.assertFalse(assignment.gaps())
        self.assertEqual([(r["zip"], r["avg_sale_amount"], r["rank"]) for r in assignment.rows],
                         [("32210", 200000, 1), ("32211", 90000, 2)])
        self.assertIn("32210: 2 (avg sale amount 200,000)", assignment.finish("", [])[0])
        facts, rows = calculations.analyze([table], {"dataset": "sold-properties", "group_by": "sale_date:month"})
        self.assertEqual(sorted(r["sale_date:month"] for r in rows), ["2026-08", "2026-09", "2026-10"])
        facts, _ = calculations.analyze([table], {"dataset": "sold-properties", "where": {"distressors": "vacant"},
                                                  "metrics": [{"op": "share", "field": "is_in_my_records"},
                                                              {"op": "avg", "field": "investor_score"}]})
        self.assertEqual(facts["selected"], 1)
        facts, _ = calculations.analyze([table], {"dataset": "sold-properties",
                                                  "where": {"sale_date": {"gte": "2026-09-01"}},
                                                  "metrics": [{"op": "share", "field": "is_in_my_records"}]})
        self.assertEqual((facts["selected"], facts["metrics"]["share_is_in_my_records"]["value"]), (2, 50.0))
        table["scope"]["county"] = "Clay"
        self.assertTrue(assignment.gaps())

    def test_siftmap_results_any_question_and_refusal_over_the_row_limit(self):
        homes = [{"id": str(9000 + i), "address": f"{i} Map Rd, Jacksonville, FL 3221{i % 2}", "county": "Duval",
                  "state": "FL", "propertyUse": "Condo" if i % 3 == 0 else "SFR", "estimatedValue": 100000 + 10000 * i,
                  "absenteeOwner": i % 2 == 0, "parcel_boundary": "POLYGON-BIG"} for i in range(7)]
        query = {"query": {"addresses": [{"type": "zip", "search": "32210"}], "filters": {}}}
        pages = []

        def page(account, q, size, offset):
            pages.append(offset)
            return {"total": len(homes), "rows": homes[offset:offset + 3]}

        request = {"source": "siftmap", "args": {"query": {"zip": "32210"}}}
        with patch.object(self.lib.Account, "map_query", return_value=query), \
                patch.object(self.lib.Account, "map_page", page):
            proof, table = self.read(request)
            self.assertTrue(proof["ok"], proof)
            self.assertEqual(pages, [0, 3, 6])
            self.assertNotIn("POLYGON", str(table))
            self.assertEqual(table["rows"][1]["zip"], "32211")
            pages.clear()
            with patch.object(datasets, "MAX_ROWS", 5):
                proof, _ = self.read(request)
                self.assertIn("over the 5-row limit", proof["error"])
                self.assertEqual(pages, [0])
        facts, rows = calculations.analyze([table], {"dataset": "siftmap", "group_by": "propertyUse", "metrics": [
            {"op": "median", "field": "estimatedValue"}, {"op": "share", "field": "absenteeOwner"}]})
        self.assertEqual({r["propertyUse"]: (r["count"], r["median_estimatedValue"]) for r in rows},
                         {"SFR": (4, 130000), "Condo": (3, 130000)})
        text = "In SiftMap, what's the median estimated value of absentee homes in 32210?"
        goal = objectives.contract(text)
        self.assertEqual((goal["required_data"], goal["operations"]), (["siftmap"], ["aggregate"]))
        saved = {**table, "source": "siftmap-filter", "id": "siftmap-filter-1"}
        assignment = objectives.Assignment({"text": text, "objective": goal, "datasets": [saved]})
        assignment.calculate({"dataset": "siftmap-filter", "where": {"absenteeOwner": True},
                              "metrics": [{"op": "median", "field": "estimatedValue"}]})
        self.assertFalse(assignment.gaps())
        with patch.object(self.lib.Account, "map_query", return_value={"pending": {"neighborhoods": ["Avondale", "Avondale East"]}}):
            self.assertIn("Avondale East", self.read(request)[0]["error"])

    def test_catalogs_deals_and_unrelated_questions_get_their_own_source(self):
        self.fixture.extra["/list/"] = {"count": 2, "results": [
            {"uuid": ident(1), "title": "Absentee Owners", "properties_count": 900},
            {"uuid": ident(2), "title": "Vacant", "properties_count": 120}]}
        self.fixture.extra["/deal/"] = {"count": 2, "results": [
            {"uuid": ident(3), "prop": ident(1), "deal_type": "wholesale", "profit": "12500.00",
             "prices": {"projected_assignment_fee": 15000}},
            {"uuid": ident(4), "prop": ident(2), "deal_type": "wholesale", "profit": "7500.50",
             "prices": {"projected_assignment_fee": 9000}}]}
        proof, lists = self.read({"source": "lists", "args": {}})
        self.assertTrue(proof["ok"], proof)
        facts, rows = calculations.analyze([lists], {"dataset": "lists", "rank_by": "records",
                                                     "metrics": [{"op": "sum", "field": "records"}]})
        self.assertEqual((facts["metrics"]["sum_records"]["value"], rows[0]["title"]), (1020, "Absentee Owners"))
        _, deals = self.read({"source": "deals", "args": {}})
        facts, _ = calculations.analyze([deals], {"dataset": "deals", "metrics": [
            {"op": "sum", "field": "profit"}, {"op": "avg", "field": "prices_projected_assignment_fee"}]})
        self.assertEqual(facts["metrics"]["sum_profit"]["value"], 20000.5)
        self.assertEqual(facts["metrics"]["avg_prices_projected_assignment_fee"]["value"], 12000)
        self.assertEqual(deals["rows"][0]["record"], ident(1))
        for text, source in (("What are my biggest lists?", "lists"), ("What's the average profit on all our deals?", "deals"),
                             ("Who used property usage this month? Check the usage history.", "usage-history"),
                             ("Break down every Market Finder neighborhood in Duval County, FL by median rent.",
                              "market-neighborhoods")):
            self.assertEqual(objectives.contract(text)["required_data"], [source], text)
        self.assertFalse(objectives.contract("How much equity does 123 Main St have in my records?")["required_data"])

    def test_place_lookup_answers_one_county_and_asks_when_ambiguous(self):
        account = self.lib.Account()
        zip_hit = account.place_lookup("32209")
        self.assertEqual(zip_hit["answer"], {"type": "zip", "state": "FL", "county": "Duval", "fips": "12031"})
        self.assertNotIn("PRIVATE-OWNER", str(zip_hit))
        city = account.place_lookup("Jacksonville")
        self.assertNotIn("answer", city)
        self.assertEqual({m["state"] for m in city["matches"]}, {"FL", "NC"})
        self.assertIn("Several places match", city["note"])
        florida = account.place_lookup("Jacksonville", "Florida")
        self.assertEqual(florida["answer"]["county"], "Duval")
        self.assertEqual(len(florida["matches"]), 1)  # Jacksonville Beach is a different city.
        split = account.place_lookup("72023")
        self.assertNotIn("answer", split)
        self.assertIn("several counties", split["note"])
        self.assertIn("No ZIP, city", account.place_lookup("Nowhere")["note"])
        with self.assertRaisesRegex(self.lib.CRMError, "not a US state"):
            account.place_lookup("Jacksonville", "Floridaa")

    def test_ordered_plan_steps_upfront_validation_and_scope_imperatives(self):
        from app import scope

        # Negated explain & imperatives during an active task never trigger the off-topic steer.
        self.assertEqual(
            scope.question("Yeah, I don't want you to tell me about everything. I want you just to go through and just give me the result.",
                           "Duval Hot Leads", active=True),
            "",
        )
        self.assertEqual(scope.question("I want you to finish your assignment.", "", active=True), "")
        self.assertEqual(scope.question("What is the weather in Ohio?", "Duval Hot Leads", active=True), scope.STEER)
        self.assertEqual(scope.question("Pull market weather for Citrus County, FL.", "Duval Hot Leads", active=True), "")

        # Upfront plan validation catches missing custom_fields, details, wrong source for distressors, bad filters.
        agent = type("Agent", (), {"name": "atlas"})()
        assignment = objectives.Assignment({"text": "Hot Leads in Duval, rank zips and top distressor"})
        with self.assertRaisesRegex(ValueError, "custom_fields = true"):
            assignment.plan({
                "objective": "Average custom asking price",
                "required_data": ["records"],
                "completion_criteria": "average",
                "steps": [{"id": "r1", "source": "records", "args": {"filters": {"property_type": "clean"}},
                           "needs_columns": ["custom.Asking Price"]}],
            })
        with self.assertRaisesRegex(ValueError, "details = true"):
            assignment.plan({
                "objective": "Beds and equity on records",
                "required_data": ["records"],
                "completion_criteria": "avg beds",
                "steps": [{"id": "r1", "source": "records", "args": {"filters": {"property_type": "clean"}},
                           "needs_columns": ["beds", "equity_percent"]}],
            })
        with self.assertRaisesRegex(ValueError, "use sold-properties instead"):
            assignment.plan({
                "objective": "Top distressor by zip",
                "required_data": ["sold-zips"],
                "completion_criteria": "top distressor",
                "steps": [{"id": "s1", "source": "sold-zips",
                           "args": {"county": "Duval", "state": "FL", "last_months": 6},
                           "needs_columns": ["distressors"]}],
            })
        with self.assertRaisesRegex(ValueError, "does not support filter"):
            assignment.plan({
                "objective": "High score sales",
                "required_data": ["sold-properties"],
                "completion_criteria": "sales",
                "steps": [{"id": "s1", "source": "sold-properties",
                           "args": {"county": "Duval", "state": "FL", "last_months": 6,
                                    "filters": {"investor_score": 90}}}],
            })

        # Ordered steps enforce depends_on at read_dataset time.
        children = []
        plan_out = assignment.plan({
            "objective": "Read Hot Leads first, then pull Duval Sold Properties with distressors",
            "required_data": ["column-cards", "sold-properties"],
            "operations": ["group", "rank"],
            "completion_criteria": "verified zip rank and top distressor",
            "steps": [
                {"id": "hot_leads", "source": "column-cards", "args": {"column_uuid": "Hot Leads"},
                 "needs_columns": ["zip", "address"]},
                {"id": "duval_sales", "source": "sold-properties",
                 "args": {"county": "Duval", "state": "FL", "last_months": 6},
                 "depends_on": ["hot_leads"], "needs_columns": ["zip", "distressors"]},
            ],
        })
        self.assertTrue(plan_out["ok"])
        collect = next(t for t in assignment.tools(agent, children) if t.name == "read_dataset").run
        with self.assertRaisesRegex(ValueError, "Step 'duval_sales' cannot run yet; complete 'hot_leads'"):
            collect({"source": "sold-properties", "args": {"county": "Duval", "state": "FL", "last_months": 6}})
        # Step 1 is allowed to run.
        first = collect({"source": "column-cards", "args": {"column_uuid": "Hot Leads"}})
        self.assertIn("pending", first)
        # Once step 1 completes in tables, step 2 is unblocked and gaps only lists step 2.
        assignment.tables.append({"id": "column-cards-1", "source": "column-cards", "rows": [{"zip": "32218"}],
                                  "scope": {"column": "Hot Leads"}, "issues": []})
        self.assertIn("step 'duval_sales' (sold-properties)", assignment.gaps())
        self.assertNotIn("step 'hot_leads' (column-cards)", assignment.gaps())
        second = collect({"source": "sold-properties", "args": {"county": "Duval", "state": "FL", "last_months": 6}})
        self.assertIn("pending", second)

    def test_join_limit_keeps_the_full_match_and_the_answer_walks_the_assignment(self):
        records = {
            "id": "records-1", "source": "records", "issues": [],
            "scope": {}, "coverage": {"details": 4}, "as_of": "2026-12-19T19:32:06+00:00",
            "rows": [
                {"zip": "32218", "county": "Duval", "state": "FL", "system_lists": ["Absentee Owners", "High Equity"]},
                {"zip": "32218", "county": "Duval", "state": "FL", "system_lists": ["Absentee Owners"]},
                {"zip": "32218", "county": "Duval", "state": "FL", "system_lists": ["Senior Homeowners"]},
                {"zip": "32547", "county": "Okaloosa", "state": "FL", "system_lists": ["Vacant"]},
            ],
        }
        sold = {
            "id": "sold-zips-1", "source": "sold-zips", "issues": [], "as_of": "2026-12-19T19:29:44+00:00",
            "scope": {"county": "Duval", "state": "FL", "months": ["2026-05-01", "2026-10-01"],
                      "last_months": 6, "filters": {}},
            "rows": [{"zip": "32209", "investor_transactions": 260},
                     {"zip": "32218", "investor_transactions": 257},
                     {"zip": "32210", "investor_transactions": 220}],
        }
        sales = {
            "id": "sold-properties-1", "source": "sold-properties", "issues": [],
            "as_of": "2026-12-19T19:29:17+00:00",
            "scope": {"county": "Duval", "state": "FL", "last_months": 6, "filters": {}},
            "rows": [
                {"zip": "32218", "distressors": ["Absentee", "High equity"], "is_in_my_records": False},
                {"zip": "32209", "distressors": ["Absentee"], "is_in_my_records": False},
                {"zip": "32210", "distressors": ["Senior"], "is_in_my_records": True},
            ],
        }
        facts, rows = calculations.analyze(
            [records, sold],
            {"dataset": "records", "join": "sold-zips", "on": "zip", "rank_by": "investor_transactions",
             "where": {"county": "Duval", "state": "FL"}, "limit": 1},
        )
        self.assertEqual((facts["selected"], facts["excluded"], facts["matched"], facts["output_rows"]), (3, 1, 3, 1))
        self.assertEqual(facts["first_matches"][0]["leads"], 3)
        self.assertEqual(len(rows), 1)
        text = (
            "Take our records page and the system lists on those records. Cross-check Duval County "
            "sold properties for the last 6 months, rank the top zip codes, and compare distressor combinations."
        )
        goal = objectives.contract(text)
        assignment = objectives.Assignment({"text": text, "objective": goal, "datasets": [records, sold, sales]})
        assignment.calculate({"dataset": "records", "join": "sold-zips", "on": "zip",
                              "rank_by": "investor_transactions", "where": {"county": "Duval", "state": "FL"},
                              "limit": 1})
        self.assertFalse(assignment.gaps())
        answer, proof, _ = assignment.finish("Done.", assignment.gaps())
        self.assertTrue(proof["ok"])
        self.assertIn("You have 4 records.", answer)
        self.assertIn("1 are outside Duval County.", answer)
        self.assertIn("3 are in Duval County.", answer)
        self.assertIn("All 3 of those are in ZIP 32218.", answer)
        self.assertIn("Duval County has 3 ZIPs with investor sales.", answer)
        self.assertIn("ZIP 32218 ranks 2 with 257 investor transactions", answer)
        self.assertNotIn("3 of your records are in ZIP 32218", answer)
        self.assertIn("1 of 3 sold properties are already in your records.", answer)
        self.assertIn("Absentee (2 sales; 2 of your records on Absentee Owners)", answer)
        self.assertIn("High equity (1 sale; 1 of your records on High Equity)", answer)

    def test_records_filters_holds_steer_and_partial_finish(self):
        from app import scope

        self.assertFalse(objectives.held("How many 3 beds do I have in the account? Do not use bedrooms."))
        self.assertFalse(objectives.held("Check if I have records in Duval."))
        self.assertTrue(objectives.held("Don't count the records."))
        self.assertEqual(scope.question("What is a tool branch limit?", "Duval Hot Leads", active=True), "")
        records_ask = "Filter the records page for the Lead Management board, all phases, beds 3 or more."
        self.assertNotIn("board", objectives.contract(records_ask)["required_data"])
        self.assertEqual(
            objectives.contract("Read every address on the Intake board.")["required_data"],
            ["board"],
        )
        assignment = objectives.Assignment({
            "text": "How many 3-bedroom records are in the account?",
            "objective": {"objective": "count", "required_data": ["records"], "operations": [], "status": "open"},
        })
        assignment.reads.append({"action": "record-count", "ok": True, "facts": {"count": 160}})
        answer, proof, _ = assignment.finish("There are 160 three-bed records.", ["analyze_data: filter"])
        blocked = objectives.Assignment({
            "text": "Rank the board.",
            "objective": {"objective": "rank", "required_data": ["board"], "operations": [], "status": "open"},
        })
        dropped, _, _ = blocked.finish("We ranked everyone first.", ["complete board data"])
        self.assertNotIn("ranked everyone", dropped)
        self.assertFalse(proof["ok"])
        self.assertIn("160", answer)
        self.assertIn("couldn't verify", answer)

        account = self.lib.Account()
        ready = account._ids_for_titles({
            "any_lists": ["Probate"],
            "any_system_lists": ["Absentee Owners"],
            "any_property_status": ["New Lead"],
            "any_boards": ["Lead Management"],
            "any_structure_type": ["SFR"],
            "must_not": {"any_tags": ["Dead"]},
        })
        self.assertEqual(ready["any_lists"], [ident(51)])
        self.assertEqual(ready["any_system_lists"], [ident(52)])
        self.assertEqual(ready["any_property_status"], ["New Lead"])
        self.assertEqual(ready["any_boards"], [ident(99)])
        self.assertEqual(ready["any_structure_type"], ["Single Family Residential"])
        self.assertEqual(ready["must_not"]["any_tags"], [ident(53)])
        checked = account.check_filter({"any_system_lists": ["Absentee Owners"], "bedrooms": [3, None]})
        self.assertEqual(checked["filter"]["any_system_lists"], [ident(52)])
        mapped = self.lib.normalize_map_query({
            "county": "Okaloosa", "state": "FL", "in_my_account_mode": "in",
        })
        self.assertEqual(mapped["filters"]["in_my_account_mode"], "in")
        keys = account.record_filter_keys()
        self.assertIn("`any_zip5`", keys)
        self.assertIn("`bedrooms`", keys)
        self.assertIn("`any_system_lists`", keys)
        self.assertNotRegex(keys, r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

        self.fixture.extra[f"/siftline/board/{ident(99)}/"] = dict(self.fixture.board)
        self.fixture.extra["/column/"] = {"count": len(self.fixture.phases), "results": self.fixture.phases}
        title, phases = account.board_phases("Lead Management")
        self.assertEqual(title, "Lead Management")
        self.assertEqual(len(phases), 10)

    def test_st_johns_buy_box_is_not_a_zip_rank_and_finish_keeps_the_lists(self):
        ask = (
            "Actually, yeah, let's just do that. And then, and then using sold properties, uh, look at the "
            "last six months and the ZIP codes and just tell me what is the, uh, the buy block there. So what "
            "is the most prominent, you know, list combination?"
        )
        goal = objectives.contract(ask)
        self.assertEqual(goal["required_data"], ["sold-properties"])
        self.assertNotIn("rank", goal["operations"])
        self.assertEqual(goal.get("last_months"), 6)
        rank = objectives.contract(
            "Using sold properties, rank the top ZIP codes by investor transactions over the last six months."
        )
        self.assertIn("sold-zips", rank["required_data"])
        self.assertIn("rank", rank["operations"])
        sales = {
            "id": "sold-properties-sj", "source": "sold-properties", "issues": [],
            "as_of": "2026-12-19T23:24:30+00:00",
            "scope": {"county": "St. Johns", "state": "FL", "last_months": 6, "filters": {}},
            "rows": [
                {"zip": "32092", "property_type_group": "single_family_residence", "beds": 3,
                 "sale_amount": 346000, "year_built": 2004, "distressors": ["Free and clear", "Absentee"]},
                {"zip": "32092", "property_type_group": "single_family_residence", "beds": 3,
                 "sale_amount": 420000, "year_built": 2010, "distressors": ["Free and clear"]},
                {"zip": "32084", "property_type_group": "single_family_residence", "beds": 4,
                 "sale_amount": 562000, "year_built": 1998, "distressors": ["High equity"]},
                {"zip": "32080", "property_type_group": "condo", "beds": 2,
                 "sale_amount": 280000, "year_built": 1985, "distressors": ["Absentee"]},
            ],
        }
        assignment = objectives.Assignment({"text": ask, "objective": goal, "datasets": [sales]})
        assignment.calculate({"dataset": "sold-properties", "metrics": [{"op": "count"}]})
        self.assertFalse(assignment.gaps())
        answer, proof, _ = assignment.finish("Done.", assignment.gaps())
        self.assertTrue(proof["ok"])
        self.assertIn("Buy box:", answer)
        self.assertIn("single family residence 75.0%", answer)
        self.assertIn("3 bed 50.0%", answer)
        self.assertIn("top lists:", answer)
        self.assertIn("Free and clear", answer)
        self.assertNotIn("I ranked", answer)

    def test_three_siftmap_zips_must_combine_and_purchase_price_needs_details(self):
        def table(ident, zip_code, n, value):
            return {
                "id": ident, "source": "siftmap", "issues": [],
                "as_of": "2026-12-19T23:27:00+00:00",
                "scope": {"applied": {"addresses": [{"type": "zip", "search": zip_code}]}},
                "rows": [{"property_id": f"{zip_code}-{i}", "zip": zip_code, "estimatedValue": value}
                         for i in range(n)],
            }
        tables = [table("siftmap-aaa", "32092", 3, 400000),
                  table("siftmap-bbb", "32084", 2, 350000),
                  table("siftmap-ccc", "32080", 1, 448250)]
        ask = ("Look at SiftMap flips in those top ZIP codes over the last 9 months and give me the "
               "average wholesale buy price.")
        goal = objectives.contract(ask)
        self.assertIn("siftmap", goal["required_data"])
        self.assertTrue(goal.get("price_history"))
        assignment = objectives.Assignment({"text": ask, "objective": goal, "datasets": tables})
        assignment.calculate({"dataset": "siftmap-ccc", "metrics": [
            {"op": "count", "field": "property_id"}, {"op": "avg", "field": "estimatedValue"}]})
        gaps = assignment.gaps()
        self.assertIn("combine every compatible siftmap dataset", gaps)
        self.assertIn("open map-detail for price history", gaps)
        self.assertIn("purchase price is not estimated value", gaps)
        facts, rows = calculations.analyze(tables, {"dataset": "siftmap", "metrics": [{"op": "count"}]})
        self.assertEqual(facts["selected"], 6)
        self.assertTrue(facts["dataset"].startswith("siftmap+"))
        self.assertEqual(len(rows), 6)
        assignment.calculate({"dataset": "siftmap", "metrics": [{"op": "count"}]})
        assignment.reads.append({"action": "map-detail", "ok": True, "facts": {"count": 6}})
        self.assertFalse(assignment.gaps())
        answer, proof, _ = assignment.finish("4 matching SiftMap properties.", assignment.gaps())
        self.assertTrue(proof["ok"])
        self.assertIn("6 matching SiftMap properties", answer)
        self.assertNotIn("4 matching", answer)

    def test_compatible_slices_union_for_any_geography_and_keep_flexibility(self):
        def sift(ident, kind, name, n, filters=None):
            return {
                "id": ident, "source": "siftmap", "issues": [], "as_of": "2026-12-19T23:40:00+00:00",
                "scope": {"applied": {"addresses": [{"type": kind, "search": name}],
                                      "filters": filters or {"extra_last_sale_investor_transaction_type": ["flip"]}}},
                "rows": [{"property_id": f"{ident}-{i}", "city": name if kind == "city" else "",
                          "county": name if kind == "county" else "St. Johns",
                          "neighborhood": name if kind == "neighborhood" else "",
                          "zip": name if kind == "zip" else "32084", "estimatedValue": 300000 + i}
                         for i in range(n)],
            }

        cities = [sift("siftmap-aug", "city", "St. Augustine", 2),
                  sift("siftmap-pv", "city", "Ponte Vedra", 1)]
        ask = "Average estimated value of SiftMap flips in those cities."
        assignment = objectives.Assignment({
            "text": ask,
            "objective": {"objective": ask, "required_data": ["siftmap"], "operations": ["aggregate"]},
            "datasets": cities,
        })
        assignment.calculate({"dataset": "siftmap-aug", "metrics": [{"op": "avg", "field": "estimatedValue"}]})
        self.assertIn("combine every compatible siftmap dataset", assignment.gaps())
        facts, _ = calculations.analyze(cities, {"dataset": "siftmap", "metrics": [{"op": "count"}]}, objective=ask)
        self.assertEqual(facts["selected"], 3)

        one = "Average estimated value of SiftMap flips in St. Augustine only."
        sliced = objectives.Assignment({"text": one, "objective": {"objective": one, "required_data": ["siftmap"]},
                                        "datasets": cities})
        sliced.calculate({"dataset": "siftmap-aug", "metrics": [{"op": "avg", "field": "estimatedValue"}]})
        self.assertFalse(any("combine every" in gap for gap in sliced.gaps()))

        hoods = [sift("siftmap-n1", "neighborhood", "Sawgrass", 2),
                 sift("siftmap-n2", "neighborhood", "Palencia", 2)]
        hood_ask = "How many SiftMap flips in those neighborhoods?"
        hoods_asg = objectives.Assignment({"text": hood_ask, "objective": {"objective": hood_ask, "required_data": ["siftmap"]},
                                           "datasets": hoods})
        hoods_asg.calculate({"dataset": "siftmap-n1", "metrics": [{"op": "count"}]})
        self.assertIn("combine every compatible siftmap dataset", hoods_asg.gaps())
        facts, _ = calculations.analyze(hoods, {"dataset": "siftmap", "metrics": [{"op": "count"}]}, objective=hood_ask)
        self.assertEqual(facts["selected"], 4)

        mixed = [sift("siftmap-flip", "zip", "32092", 1),
                 sift("siftmap-abs", "zip", "32084", 1, filters={"extra_owner_absentee": True})]
        with self.assertRaisesRegex(ValueError, "different questions"):
            calculations.analyze(mixed, {"dataset": "siftmap", "metrics": [{"op": "count"}]})

        compare = "Compare SiftMap flips in Duval vs Clay."
        counties = [sift("siftmap-duval", "county", "Duval", 2),
                    sift("siftmap-clay", "county", "Clay", 1)]
        with self.assertRaisesRegex(ValueError, "Compare those"):
            calculations.analyze(counties, {"dataset": "siftmap", "metrics": [{"op": "count"}]}, objective=compare)
        vs = objectives.Assignment({"text": compare, "objective": {"objective": compare, "required_data": ["siftmap"]},
                                    "datasets": counties})
        vs.calculate({"dataset": "siftmap-duval", "metrics": [{"op": "count"}]})
        self.assertFalse(any("combine every" in gap for gap in vs.gaps()))

        records = [
            {"id": "records-1", "source": "records", "issues": [], "as_of": "t", "scope": {"filters": {"beds": 3}},
             "rows": [{"record": "aaa", "address": "", "zip": "32201"}]},
            {"id": "records-2", "source": "records", "issues": [], "as_of": "t", "scope": {"filters": {"beds": 3}},
             "rows": [{"record": "aaa", "address": "", "zip": "32201"}, {"record": "bbb", "address": "", "zip": "32202"}]},
        ]
        facts, rows = calculations.analyze(records, {"dataset": "records", "metrics": [{"op": "count"}]})
        self.assertEqual((facts["selected"], len(rows)), (2, 2))

        z1 = {"id": "sold-zips-1", "source": "sold-zips", "issues": [], "as_of": "t",
              "scope": {"county": "Duval", "state": "FL"}, "rows": [{"zip": "32201", "investor_transactions": 10}]}
        z2 = {"id": "sold-zips-2", "source": "sold-zips", "issues": [], "as_of": "t",
              "scope": {"county": "Clay", "state": "FL"}, "rows": [{"zip": "32003", "investor_transactions": 4}]}
        with self.assertRaisesRegex(ValueError, "county universe"):
            calculations.analyze([z1, z2], {"dataset": "sold-zips", "rank_by": "investor_transactions"})

        sales_a = {"id": "sp-a", "source": "sold-properties", "issues": [], "as_of": "t",
                   "scope": {"county": "St. Johns", "state": "FL", "last_months": 6, "filters": {"zips": ["32092"]}},
                   "rows": [{"sale": "1", "property_type_group": "sfr", "beds": 3, "sale_amount": 100,
                             "year_built": 2000, "distressors": ["Absentee"]}]}
        sales_b = {"id": "sp-b", "source": "sold-properties", "issues": [], "as_of": "t",
                   "scope": {"county": "St. Johns", "state": "FL", "last_months": 6, "filters": {"zips": ["32084"]}},
                   "rows": [{"sale": "2", "property_type_group": "condo", "beds": 2, "sale_amount": 200,
                             "year_built": 1990, "distressors": ["Vacant"]},
                            {"sale": "3", "property_type_group": "condo", "beds": 2, "sale_amount": 220,
                             "year_built": 1991, "distressors": ["Vacant"]}]}
        profile = calculations.sold_profile([sales_a, sales_b], "buy box and list combination")
        self.assertIn("condo", profile)
        self.assertIn("Vacant", profile)
        self.assertNotIn("sfr 100.0%", profile)

        loose = objectives.Assignment({
            "text": "Average those SiftMap results.",
            "objective": {"objective": "Average those SiftMap results.", "required_data": [], "operations": []},
            "datasets": cities,
        })
        loose.calculate({"dataset": "siftmap-aug", "metrics": [{"op": "avg", "field": "estimatedValue"}]})
        self.assertIn("combine every compatible siftmap dataset", loose.gaps())

        snap = objectives.snapshot({
            "finished_at": "now",
            "payload": {"objective": {}},
            "result": {"evidence": {"facts": {"datasets": [
                {"scope": {}, "source": "siftmap", "row_count": 1, "complete": True, "gaps": []}
                for _ in range(4)
            ]}}},
        })
        self.assertEqual(len(snap["datasets"]), 4)

        with patch.object(datasets, "MAX_ROWS", 2):
            with self.assertRaisesRegex(ValueError, "over the 2-row limit"):
                calculations.analyze(cities, {"dataset": "siftmap", "metrics": [{"op": "count"}]})


if __name__ == "__main__":
    unittest.main()
