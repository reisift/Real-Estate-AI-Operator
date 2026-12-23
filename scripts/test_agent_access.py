"""Offline skill execution boundaries and county-scoped SiftMap searches."""
from __future__ import annotations

import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
with patch("dotenv.load_dotenv", return_value=False):
    import datasift_account as client
    from app import bus, config, jobs, runner, scope, skills
    from app.registry import load_agents

ADDRESS = "17 Sample Shore, Raleigh, NC"


class Access(unittest.TestCase):
    def setUp(self):
        self.agents = load_agents()
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("httpx.Client.send", side_effect=AssertionError("unexpected network")))

    def test_preview_write_skills_stay_on_the_turn_for_every_employee(self):
        write_tools = {
            "records_filter_presets", "siftmap_filter_presets", "account_tags", "account_lists",
            "task_presets", "siftline", "custom_fields", "account_statuses", "sequences",
        }
        seen = set()
        for agent in self.agents.values():
            for tool in skills.tools_for(agent):
                if tool.name in write_tools:
                    seen.add(tool.name)
                    self.assertTrue(jobs.preview_write_tool(tool), tool.name)
                    self.assertFalse(jobs.is_background_tool(tool, {"action": "tags"}))
                    self.assertFalse(jobs.is_background_tool(tool, {"action": "create", "commit": True}))
                elif tool.name == "datasift_account":
                    self.assertFalse(jobs.preview_write_tool(tool))
                    self.assertFalse(jobs.is_background_tool(tool, {"action": "lists"}))
                elif tool.skill:
                    self.assertFalse(jobs.preview_write_tool(tool), tool.name)
                    self.assertTrue(jobs.is_background_tool(tool, {"address": ADDRESS}))
        self.assertEqual(seen, write_tools)
        quinn = self.agents["quinn"]
        tags = next(t for t in skills.tools_for(quinn) if t.name == "account_tags")
        with self.assertRaisesRegex(ValueError, "direct approval"):
            jobs.scoped_args(tags, {"action": "create", "title": "Review", "commit": True}, delegated=True)
        preview = jobs.scoped_args(tags, {"action": "create", "title": "Review"}, delegated=True)
        self.assertFalse(preview["commit"])
        self.assertNotIn("confirm", preview)

    def test_every_employee_can_read_and_preview_but_cannot_commit(self):
        with patch.object(client.Account, "_call", return_value={"count": 3}) as wire:
            for agent in self.agents.values():
                tool = next(t for t in skills.tools_for(agent) if t.name == "datasift_account")
                self.assertNotIn("commit", tool.schema["input_schema"]["properties"])
                self.assertTrue(tool.run({"action": "lists"})["ok"])
                wire.reset_mock()
                preview = tool.run({"action": "create-filter-folder", "args": {"title": "Review"}})
                self.assertFalse(preview["result"]["commit"])
                for args in (
                    {"action": "add-note", "commit": True},
                    {"action": "change-status", "confirm": "old-code"},
                    {"action": "api-call", "args": {"method": "POST", "path": "/api/internal/list/"}, "commit": "true"},
                    {"action": "create-filter-folder", "args": '{"title":"Review","commit":true}'},
                    {"action": "map-detail", "args": {"property_id": "3", "detail_opens_per_pull": 999999}},
                ):
                    with self.subTest(employee=agent.name, action=args["action"]):
                        self.assertFalse(tool.run(args)["ok"])
                wire.assert_not_called()

    def test_delegated_reads_cover_filtered_records_but_no_charge_or_write(self):
        # Keep a reviewed allowlist. A new catalog action requires a policy decision.
        reads = {name for name, action in client.ACTIONS.items() if not action["write"]}
        self.assertEqual(jobs._READS, reads | {"help"})
        agent = self.agents["diggs"]
        tool = next(t for t in skills.tools_for(agent) if t.name == "datasift_account")
        args = {"action": "records", "args": {"filters": {"county": "Wake"}, "limit": 20}}
        branch = jobs.branch(agent, tool, args, "List matching records.", delegated=True)
        self.assertTrue(branch["payload"]["safe_retry"])
        self.assertEqual(branch["payload"]["args"], args)

    def test_delegation_validates_recipient_required_inputs_and_no_circular_calls(self):
        agent = self.agents["atlas"]
        pending = []
        delegate = skills.delegate_tool(agent, pending, ancestors=["quinn"])
        ask = {"teammate": "roma", "tool": "real_estate_comping", "inputs": {"address": ADDRESS},
               "request": "Check comps.", "expected": "ARV"}
        for change in (
            {"teammate": "atlas"}, {"teammate": "quinn"}, {"teammate": "diggs"}, {"inputs": {}},
            {"tool": "datasift_account", "inputs": {"action": "map-detail", "args": {"property_id": 3}}},
            {"tool": "datasift_account", "inputs": {"action": "api-call", "args": {"method": "POST"}}},
            {"tool": "datasift_account", "inputs": {"action": "add-note", "commit": True}},
            {"inputs": {"address": ADDRESS, "commit_map": True}},
        ):
            with self.subTest(change=change):
                _, error = skills.run_tool(delegate, ask | change)
                self.assertTrue(error)
                self.assertEqual(pending, [])
        delegate.run(ask)
        delegate.run(ask)
        self.assertEqual(len(pending), 1)
        with patch.multiple(config, MEMORY_BUS=True, MAX_HOPS=1), patch.multiple(bus, _mem_tasks=[], _mem_events=[]):
            with bus.transaction() as tx:
                parent = tx.insert("atlas", "operator_message", {"ancestors": ["quinn"]}, "discord", hop=1)
                with self.assertRaisesRegex(ValueError, "Circular"):
                    bus.insert_child(tx, parent, jobs.analysis("quinn", "Read", {}, "Facts"))
                with self.assertRaisesRegex(RuntimeError, "MAX_HOPS"):
                    bus.insert_child(tx, parent, pending[0])

    def test_worker_rechecks_installs_and_blocks_hidden_writes_and_charges(self):
        target = self.agents["roma"]
        tool = next(t for t in skills.tools_for(target) if t.name == "real_estate_comping")
        args = dict(address=ADDRESS, post_note=True, commit_note=True)
        payload = dict(tool=tool.name, skill=tool.skill, owner="atlas", operator_id="op",
                       delegated=True, args=args, approvals=["post_note", "commit_map"])
        with patch.object(skills, "tools_for", return_value=[]):
            self.assertFalse(jobs.run_skill_job(target, payload)["ok"])
        script = skills._load_module(target.skills_dir / tool.skill / "scripts" / "comps.py")

        def attempt_details(address, *, post_note, commit_note, commit_map):
            self.assertFalse(post_note or commit_note or commit_map)
            # An internal neighbor open with commit=True must still hit the client-side budget.
            return script.Account().map_detail(72, commit=True)

        with patch.object(script, "run_safely", side_effect=attempt_details) as run, \
                patch.object(script.Account, "_call") as wire:
            self.assertFalse(jobs.run_skill_job(target, payload)["ok"])
            self.assertFalse(jobs.run_skill_job(target, payload | {"args": args | {"commit_map": True}})["ok"])
            run.assert_called_once()
            wire.assert_not_called()

    def test_direct_approval_is_bound_to_one_address_skill_and_turn(self):
        target = self.agents["roma"]
        tool = next(t for t in skills.tools_for(target) if t.name == "rehab_estimator")
        values = dict(address=ADDRESS, post_note=True, commit_note=True, commit_map=True)
        request = f"Run rehab for {ADDRESS}. I approve property usage. Post the report to the message board."
        payload = dict(operator_id="op", text=request)
        self.assertCountEqual(jobs.approvals(payload, values, tool.name), ["post_note", "commit_map"])
        self.assertFalse(jobs.approvals(payload, values, "real_estate_comping"))
        for modification in ({"text": "yes"}, {"text": f"Do not {request}"}, {"text": f"What if we {request}"},
                             {"text": request.replace("Raleigh", "Durham")}, {"text": f"Run comps too. {request}"},
                             {"text": request.replace("17 Sample", "71 Sample")}, {"rerun": True},
                             {"handed_off_by": "atlas"}, {"delegated": True}, {"internal": True}, {"operator_id": ""}):
            self.assertFalse(jobs.approvals(payload | modification, values, tool.name))
        given = values.copy()
        heard = f"Run rehab on {ADDRESS}. Don't spend credits or post a note."
        self.assertTrue(runner._permission(tool, given, dict(operator_id="op", text=heard), heard, ""))
        self.assertFalse(given["post_note"] or given["commit_note"])
        job = jobs.branch(target, tool, values, request, operator=payload)
        script = skills._load_module(target.skills_dir / tool.skill / "scripts" / "rehab.py")
        findings = {"ok": True, "board_note": "Generated only.", "capex": {"roof": "unknown"},
                    "rehab_plan": "Medium", "interior_plus_capex_add_on": 41000,
                    "recommended_buffered": 43000, "note_write": {"commit": True}}
        with patch.object(script, "run_safely", return_value=findings) as run:
            direct = job["payload"] | {"operator_id": "op", "owner": "roma"}
            changed = direct | {"args": values | {"address": "71 Sample Shore, Raleigh, NC"}}
            self.assertFalse(jobs.run_skill_job(target, changed)["ok"])
            run.assert_not_called()
            result = jobs.run_skill_job(target, direct)
        self.assertTrue(run.call_args.kwargs["commit_note"])
        self.assertTrue(result["facts"]["posted_to_message_board"])
        self.assertEqual(result["facts"]["findings"]["interior_plus_capex_add_on"], 41000)
        self.assertEqual(result["facts"]["findings"]["capex"], {"roof": "unknown"})

    def test_metered_allowance_is_isolated_across_concurrent_assignments(self):
        barrier = threading.Barrier(2, timeout=3)

        def run(limit):
            account = client.Account()
            account._call = Mock(return_value={})
            with account.detail_budget(limit):
                barrier.wait()
                for number in range(1, limit + 1):
                    self.assertTrue(account.map_detail(number, commit=True)["commit"])
                with self.assertRaisesRegex(client.CRMError, "usage"):
                    account.map_detail(99, commit=True)
            return account._call.call_count

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(run, [0, 2])), [0, 4])

    def test_unpersisted_pull_cannot_be_charged_again_by_correction_or_rerun(self):
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        args = {"action": "map-detail", "args": {"property_id": 72}}
        direct = "Open the SiftMap details."
        self.assertFalse(runner._permission(tool, args, {}, direct, ""))
        for data, text in (({"rerun": True}, direct), ({"correction": True}, "Use Wake instead."),
                           ({}, "Search SiftMap, don't spend credits."), ({}, "Free lookups only.")):
            with self.subTest(text=text):
                self.assertIn("No detail opened", runner._permission(tool, args, data, text, ""))
                self.assertFalse(runner._permission(tool, {"action": "map-search"}, data, text, ""))

    def test_neighborhood_picker_requires_complete_saved_inputs_and_names(self):
        offered = {"typed": ["Oak"], "neighborhoods": ["Oakwood East", "Oakwood South"]}
        query = {"ask": {"county": "Wake", "state": "NC", "neighborhood": "Oak"}, "filters": {"beds_min": 3}}

        def picker(args, result=offered):
            return jobs.neighborhood_pick({
                "payload": {"tool": "datasift_account", "args": {"action": "map-search", "args": args}},
                "result": {"evidence": {"ok": True, "facts": {"result": result}}},
            })

        valid = json.dumps({"query": json.dumps(query)})
        self.assertEqual(picker(valid)["args"]["query"], {"county": "Wake", "state": "NC", "filters": {"beds_min": 3}})
        for args in (None, "[", [], {}, {"query": "{"}, {"query": []}, {"query": {"filters": 1}}):
            self.assertIsNone(picker(args))
        for result in ({"total": 80}, {"typed": 1}, {"neighborhoods": [None]}, {"neighborhoods": "Oak"}):
            self.assertIsNone(picker(valid, offered | result))

    def test_missing_input_followups_and_weak_confirmation(self):
        prior = "Operator: Run Doors to Deal.\nYou: Which county?"
        self.assertTrue(runner.skill_was_requested("Wake County", "doors-to-deal", prior=prior))
        self.assertTrue(runner.skill_was_requested("Wake", "doors-to-deal", prior=prior))
        self.assertFalse(runner.skill_was_requested("yes", "doors-to-deal", prior=prior))
        self.assertFalse(runner.skill_was_requested("no", "doors-to-deal", prior=prior))
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        prior = "Operator: Search SiftMap for Oakwood.\nYou: Which county and state?"
        self.assertFalse(runner._voice_held(tool, "Wake, NC", prior, {"action": "map-search"}))
        self.assertTrue(runner._voice_held(tool, "Wake, NC", prior, {"action": "map-detail"}))
        self.assertFalse(runner.skill_was_requested("don't run comps", "real-estate-comping"))
        self.assertFalse(runner.skill_was_requested("yes", "real-estate-comping",
                         prior="Operator: Run comps on 17 Sample\nYou: Want to hear the assumptions?"))

    def test_voice_neighborhood_search_does_not_require_the_product_name(self):
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        prior = "Operator: Find properties in the Oakwood neighborhood.\nYou: Which county and state?"
        for heard, context in (
            ("Search the Oakwood neighborhood in Wake County, NC.", ""),
            ("Find properties in the Oakwood neighborhood in Wake County, NC.", ""),
            ("Search the Oakwood neighborhood without spending credits.", ""),
            ("Which neighborhoods match Oakwood?", ""),
            ("Search SiftMap Pro Advanced Geography for Oakwood in Wake County.", ""),
            ("Wake, NC", prior),
        ):
            with self.subTest(heard=heard):
                self.assertFalse(scope.question(heard, context))
                self.assertFalse(runner._permission(tool, {"action": "map-search"}, {"voice": True}, heard, context))
                for action in ("map-detail", "map-autocomplete"):
                    self.assertTrue(runner._permission(tool, {"action": action}, {"voice": True}, heard, context))
        pick = {"map_selection": {"query": {"neighborhood": "Oakwood East"}}}
        self.assertTrue(runner._permission(tool, {"action": "map-detail"}, pick, "Oakwood East", ""))
        for heard in ("What do you think of the Oakwood neighborhood?", "Don't search the Oakwood neighborhood.",
                      "How do I search a neighborhood?"):
            self.assertTrue(runner._voice_held(tool, heard, "", {"action": "map-search"}))

    def test_owner_can_open_price_history_but_delegated_and_private_cannot(self):
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        args = {"action": "map-detail", "args": {"property_id": [72, 73]}}
        open_ask = "Open all of those and look at the price history."
        managed = {"objective": {"required_data": ["siftmap"]}}
        self.assertFalse(runner._permission(tool, args, managed, open_ask, "", managed=True))
        prior = "Operator: Open all 168 and read the price history.\nYou: That will use property usage. Continue?"
        self.assertFalse(runner._permission(tool, args, managed, "That's fine. You can continue.", prior, managed=True))
        self.assertFalse(runner._permission(
            tool, args, managed,
            "You should be allowed to read those and give me that analysis.", "", managed=True,
        ))
        self.assertTrue(runner._permission(
            tool, args, managed, "How much will that cost?", prior, managed=True,
        ))
        self.assertTrue(runner._permission(
            tool, args, managed, "Check our account.", "", managed=True,
        ))
        self.assertTrue(runner._permission(
            tool, args, {"kind": "read_objective", "read_only": True}, open_ask, "",
        ))
        self.assertTrue(runner._permission(tool, args, {"delegated": True}, open_ask, ""))
        branch = jobs.branch(self.agents["atlas"], tool, args, open_ask, delegated=False)
        self.assertFalse(branch["payload"]["delegated"])
        self.assertFalse(branch["payload"]["safe_retry"])
        with self.assertRaisesRegex(ValueError, "unmetered"):
            jobs.branch(self.agents["atlas"], tool, args, open_ask, delegated=True)

    def test_skill_failures_are_explicit_and_exception_bodies_stay_private(self):
        tool = skills.Tool("example", "offline", {}, Mock(side_effect=RuntimeError("private provider body")))
        output, is_error = skills.run_tool(tool, {})
        self.assertTrue(is_error)
        self.assertNotIn("private provider body", output)
        for result in ({"ok": False}, {"exit_code": 4}, {"found": False}):
            tool.run = Mock(return_value=result)
            self.assertTrue(skills.run_tool(tool, {})[1])

    def test_county_then_autocomplete_then_only_the_exact_sold_properties_name(self):
        account = client.Account()
        account._finder_get = Mock(side_effect=lambda path, params: (
            {"items": [{"name": "Wake", "code": "37183"}]} if path.endswith("/counties/")
            else {"items": [{"name": name} for name in ("Oakwood South", "Oakwood East", "Lake Bend")]}
        ))
        account._call = Mock(return_value={"total_results": 15, "results": []})
        for query in ({"neighborhood": "Oakwood"}, {"filters": {"neighborhoods": '["Oakwood East"]'}},
                      {"county": "Wake", "state": "NC", "addresses": [{"type": "state", "search": "NC"}],
                       "filters": {"neighborhood": "Lake"}}):
            with self.assertRaisesRegex(client.CRMError, "county"):
                account.map_search(query)
        account._finder_get.assert_not_called()
        base = {"county": "Wake", "state": "NC", "sold_within_months": 6, "zip": "27601"}
        choices = account.map_search(base | {"neighborhood": "Oakw"})
        self.assertEqual(choices["neighborhoods"], ["Oakwood South", "Oakwood East"])
        self.assertEqual(account._finder_get.call_args.args[1], {"fips": "37183"})
        with self.assertRaisesRegex(client.CRMError, "No neighborhood"):
            account.map_search(base | {"neighborhood": "No such match"})
        account._call.assert_not_called()
        query = base | {"neighborhood": "oakwood east, NC"}
        actual = account.map_search(query)
        self.assertEqual(query["neighborhood"], "oakwood east, NC")
        self.assertEqual(actual["total"], 15)
        body = account._call.call_args.kwargs["body"]
        self.assertEqual(body["addresses"], [{"type": "county", "search": "Wake", "state": "NC"}])
        self.assertEqual(json.loads(body["filters"]["neighborhoods"]), ["Oakwood East"])
        self.assertEqual(body["filters"]["neighborhoods_mode"], "include")
        self.assertIn("extra_last_sale_date_min", body["filters"])
        self.assertIn("27601", body["filters"]["zip_codes"])

    def test_preview_write_approval_and_write_journal(self):
        from app import state
        quinn = self.agents["quinn"]
        tags = next(t for t in skills.tools_for(quinn) if t.name == "account_tags")
        with patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""), patch.dict(state._mem, {}, clear=True):
            # Preview-only instruction denies commit=True directly and in managed=True batches.
            heard = "Only preview creating a tag named Example Tag. Do not save anything."
            p1 = {"operator_id": "op", "conversation_id": "c1", "task_id": "t1", "text": heard}
            args = {"action": "create", "title": "Example Tag", "commit": True}
            self.assertTrue(runner._permission(tags, dict(args), p1, heard, ""))
            self.assertTrue(runner._permission(tags, dict(args), p1, heard, "", managed=True))
            # Record a two-item preview on turn 1.
            jobs.record_preview(p1, "account_tags", {"action": "create-folder", "title": "F1"},
                                json.dumps({"ok": True, "result": {"commit": False, "risk": "write"}}))
            jobs.record_preview(p1, "account_tags", {"action": "create", "title": "T1"},
                                json.dumps({"ok": True, "result": {"commit": False, "risk": "write"}}))
            # Same turn cannot commit; unrelated reply or changed args cannot commit.
            self.assertTrue(jobs.check_write_approval(p1, "yes", "account_tags", {"action": "create", "title": "T1", "commit": True}))
            p2 = {"operator_id": "op", "conversation_id": "c1", "task_id": "t2", "text": "yes, create them"}
            self.assertTrue(jobs.check_write_approval(p2, "what time is it", "account_tags", {"action": "create", "title": "T1", "commit": True}))
            self.assertTrue(jobs.check_write_approval(p2, "yes", "account_tags", {"action": "create", "title": "T2", "commit": True}))
            # Later turn affirmative approves both unchanged items, then consuming blocks reuse.
            self.assertEqual(jobs.check_write_approval(p2, "yes, create them", "account_tags", {"action": "create-folder", "title": "F1", "commit": True}), "")
            self.assertEqual(jobs.check_write_approval(p2, "yes, create them", "account_tags", {"action": "create", "title": "T1", "commit": True}), "")
            jobs.consume_write_approval(p2, "account_tags", {"action": "create", "title": "T1", "commit": True})
            p3 = {"operator_id": "op", "conversation_id": "c1", "task_id": "t3", "text": "yes"}
            self.assertTrue(jobs.check_write_approval(p3, "yes", "account_tags", {"action": "create", "title": "T1", "commit": True}))
            # Write journal allows recovery of the same task_id to reuse confirmed result without repeating.
            jobs.start_write_op(p2, "account_tags", {"action": "create-folder", "title": "F1", "commit": True})
            self.assertEqual(jobs.get_write_op(p2, "account_tags", {"action": "create-folder", "title": "F1", "commit": True})["status"], "in_flight")
            jobs.finish_write_op(p2, "account_tags", {"action": "create-folder", "title": "F1", "commit": True}, '{"ok":true}', False)
            self.assertEqual(jobs.get_write_op(p2, "account_tags", {"action": "create-folder", "title": "F1", "commit": True})["status"], "done")

    def test_exact_tag_matching_and_blocked_preset_plan(self):
        import importlib.util
        acct = client.Account()
        acct._cache["tag"] = [
            {"uuid": "11111111-1111-1111-1111-111111111111", "title": "Returned Mail Follow Up"},
            {"uuid": "22222222-2222-2222-2222-222222222222", "title": "Do Not Market - Retired"},
        ]
        # Interactive fuzzy resolve still works; exact=True and filter _ids_for_titles refuse near matches.
        self.assertEqual(acct.resolve("tag", "Returned Mail"), "11111111-1111-1111-1111-111111111111")
        with self.assertRaises(client.CRMError):
            acct.resolve("tag", "Returned Mail", exact=True)
        with self.assertRaises(client.CRMError):
            acct._ids_for_titles({"must_not": {"any_tags": ["Do Not Market"]}})

        spec = importlib.util.spec_from_file_location(
            "test_rp_mod", ROOT / "Skills" / "operations" / "records-filter-presets" / "scripts" / "records_presets.py"
        )
        rp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rp)

        class BlockedAcct:
            def __init__(self):
                self.writes = []
            def filter_folders(self): return []
            def filter_presets(self, folder=""): return []
            def lists(self): return []
            def _filtered(self, must): return must, {}
            def _search(self, ready): raise TimeoutError("count timed out")
            def run(self, action, args, commit=False, confirm=""):
                self.writes.append(action)
                return {"commit": commit}

        ba = BlockedAcct()
        with self.assertRaisesRegex(ValueError, "Has Phone"):
            rp._dispatch(ba, "apply", {"folder": "New Folder", "presets": [{"title": "Has Phone", "must": {"phone": 1}}]},
                         commit=True, confirm="")
        self.assertEqual(ba.writes, [])


if __name__ == "__main__":
    unittest.main()
