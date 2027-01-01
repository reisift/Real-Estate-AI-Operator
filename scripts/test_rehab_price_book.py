"""Unit tests for the rehab-estimator price book and interview flow."""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_REPO = Path(__file__).resolve().parent.parent
_SCRIPTS = _REPO / "Skills" / "sales" / "rehab-estimator" / "scripts"
sys.path.insert(0, str(_SCRIPTS))
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "clients"))
sys.path.insert(0, str(_REPO / "scripts"))

import price_book as pb  # noqa: E402
import rehab  # noqa: E402

with patch("dotenv.load_dotenv", return_value=False):
    import datasift_account as client  # noqa: E402
    import deal_packet  # noqa: E402
    from app import config, jobs, runner, skills, state  # noqa: E402
    from app.registry import load_agents  # noqa: E402

from test_agent_access import asked  # noqa: E402

ADDRESS = "41 Example Row, Sampleton, FL 33604"
SKILLS = {"rehab-estimator": "sales", "underwrite": "sales", "real-estate-comping": "sales"}


def _canonical_roma(tmp: Path):
    """Roma pointed at the canonical skills, so the test covers the source and not a stale install."""
    for name, category in SKILLS.items():
        shutil.copytree(_REPO / "Skills" / category / name, tmp / name, ignore=shutil.ignore_patterns("__pycache__"))
    return dataclasses.replace(load_agents()["roma"], skills_path=tmp)


class _Chat(unittest.TestCase):
    """Synthetic account: no CRM record, one free SiftMap row with the size, no paid detail."""

    def setUp(self):
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("httpx.Client.send", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch.object(config, "MEMORY_BUS", True))
        self.enterContext(patch.object(state, "_mem", {}))
        self.enterContext(patch.dict(os.environ, {"DATASIFT_API_KEY": "synthetic-account-a"}))
        self.enterContext(patch.object(client.Account, "find_record", return_value=[]))
        self.enterContext(patch.object(client.Account, "map_find", return_value={
            "properties": [{"address": ADDRESS, "squareFeet": 1000}]}))
        self.enterContext(patch.object(client.Account, "map_detail", side_effect=AssertionError("no paid detail")))
        (_REPO / ".cache").mkdir(exist_ok=True)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=_REPO / ".cache")))
        self.enterContext(patch.object(deal_packet, "CACHE", tmp / "packets"))
        self.roma = _canonical_roma(tmp / "skills")
        self.tools = {t.name: t for t in skills.tools_for(self.roma)}

    def book(self, args: dict, *, operator: str = "op-a") -> dict:
        with skills.trusted_turn({"operator_id": operator}):
            return self.tools["rehab_price_book"].run(args)

    def save(self, action: str, operator: str = "op-a", **change) -> dict:
        base = self.book({"action": "show"})["revision"]
        args = {"action": action, "base_revision": base, **change}
        self.assertFalse(self.book(args, operator=operator).get("commit", True))
        return self.book(args | {"commit": True}, operator=operator)

    def estimate(self, **extra) -> dict:
        """The full script result the adapter produced, checked against what the model was shown."""
        args = {"address": ADDRESS, "gla": 1000, "arv": 200000, "scenario": "medium", **extra}
        module = skills._load_module(self.roma.skills_dir / "rehab-estimator" / "scripts" / "rehab.py")
        seen = []
        real = module.run_safely

        def capture(*a, **kw):
            seen.append(real(*a, **kw))
            return seen[-1]

        with skills.trusted_turn({"operator_id": "op-a"}), patch.object(module, "run_safely", side_effect=capture):
            shown = json.loads(skills.run_tool(self.tools["rehab_estimator"], args)[0])
        if shown.get("ok") is False:
            return shown
        self.assertEqual(shown["findings"]["scenarios"], seen[0]["scenarios"])
        self.assertEqual(shown["findings"]["price_revision"], seen[0]["price_revision"])
        return seen[0]


class OneOffer(_Chat):
    """S06: the structured estimate, its note, underwriting, the export and the cache use one MAO."""

    def test_every_medium_result_shows_the_same_offer(self):
        saved = self.save("set", updates=[{"key": "contingency_pct", "price": 0.15},
                                          {"key": "wholesale_fee", "price": 20000}])
        self.assertTrue(saved["committed"], saved)
        rehab_out = self.estimate()
        medium = next(r for r in rehab_out["scenarios"] if r["scenario"] == "medium")
        self.assertEqual((medium["ppsf"], medium["buffered"], medium["mao"]), (25.0, 28750, 91250))
        note = rehab._note_text(rehab_out, agent="roma")
        self.assertIn("MAO $91,250", next(line for line in note.splitlines() if line.startswith("medium")))
        self.assertNotIn("96,250", note)
        numbers = deal_packet.offer({"subject": {}}, rehab_out, arv=200000)
        self.assertEqual((numbers["rough_mao"], numbers["fee"], numbers["price_revision"]),
                         (91250, 20000, rehab_out["price_revision"]))
        self.assertIn("$91,250", deal_packet.note(ADDRESS, "quick", numbers, None, agent="Roma"))

    def test_underwrite_reuses_a_cached_rehab_only_on_the_same_price_revision(self):
        self.save("set", updates=[{"key": "contingency_pct", "price": 0.15}, {"key": "wholesale_fee", "price": 20000}])
        first = self.estimate()
        deal_packet.save(ADDRESS, "comps", {"ok": True, "subject": {"formatted": ADDRESS},
                                            "arv": {"anchor_value": 200000}})
        uw = {"address": ADDRESS, "arv": 200000, "spend_usage": False, "buyers": False}
        with skills.trusted_turn({"operator_id": "op-a"}):
            cached = self.tools["underwrite"].run(uw)
        self.assertIs(cached.get("rehab_from_cache"), True, cached)
        self.assertEqual((cached["offer"]["amount"], cached["price_revision"]), (91250, first["price_revision"]))
        self.save("set", updates=[{"key": "wholesale_fee", "price": 25000}])
        with skills.trusted_turn({"operator_id": "op-a"}):
            fresh = self.tools["underwrite"].run(uw)
        self.assertIs(fresh.get("rehab_from_cache"), False, fresh)
        self.assertEqual(fresh["offer"]["amount"], 200000 * 0.70 - 28750 - 25000)
        self.assertNotEqual(fresh["price_revision"], first["price_revision"])
        self.assertIn("$86,250", fresh["board_note"])


class TrustedScope(_Chat):
    """S07: account and reviewer come from the task, the same scope for reads, edits and estimates."""

    def test_two_accounts_keep_their_own_books_and_ignore_a_named_account(self):
        for key, per_sqft in (("synthetic-account-a", 40), ("synthetic-account-b", 35)):
            with patch.dict(os.environ, {"DATASIFT_API_KEY": key}):
                saved = self.save("set_tiers", tier_updates={"medium": {"per_sqft": per_sqft}})
                self.assertTrue(saved["committed"], saved)
        for key, per_sqft in (("synthetic-account-a", 40.0), ("synthetic-account-b", 35.0)):
            with self.subTest(account=key), patch.dict(os.environ, {"DATASIFT_API_KEY": key}):
                medium = next(r for r in self.estimate()["scenarios"] if r["scenario"] == "medium")
                self.assertEqual((medium["ppsf"], medium["price_source"]), (per_sqft, "your price"))
                shown = self.book({"action": "show", "account_id": "synthetic-account-b"})
                self.assertEqual(shown["tiers"]["medium"]["per_sqft"], per_sqft)

    def test_reviewer_is_the_operator_on_the_task_not_the_tool_input(self):
        saved = self.save("set", operator="op-a", updates=[{"key": "door_knobs", "price": 20}], reviewer="someone")
        self.assertEqual(saved["reviewer"], "op-a")
        stored = state.get(skills._rehab_price_book_key())
        self.assertEqual(stored["history"][-1]["reviewer"], "op-a")

    def test_missing_book_uses_defaults_but_a_storage_failure_stops(self):
        missing = self.estimate()
        self.assertTrue(missing["interview_needed"])
        self.assertEqual(next(r for r in missing["scenarios"] if r["scenario"] == "medium")["ppsf"], 25.0)
        module = skills._load_module(self.roma.skills_dir / "rehab-estimator" / "scripts" / "rehab.py")
        with patch.object(state, "get", side_effect=OSError("db down")), \
                patch.object(module, "run_safely") as run:
            failed = self.estimate()
            self.assertFalse(self.book({"action": "show"})["ok"])
            with skills.trusted_turn({"operator_id": "op-a"}):
                uw = self.tools["underwrite"].run({"address": ADDRESS, "arv": 200000})
        run.assert_not_called()
        self.assertFalse(failed["ok"])
        self.assertIn("Couldn't read your saved rehab prices", failed["error"])
        self.assertFalse(uw["ok"])

    def test_concurrent_edits_from_one_revision_leave_one_visible_conflict(self):
        base = self.book({"action": "show"})["revision"]
        first = {"action": "set", "base_revision": base, "updates": [{"key": "door_knobs", "price": 20}]}
        second = {"action": "set", "base_revision": base, "updates": [{"key": "lvp", "price": 4.5}]}
        self.assertFalse(self.book(first)["commit"])
        self.assertFalse(self.book(second)["commit"])
        self.assertTrue(self.book(first | {"commit": True})["committed"])
        lost = self.book(second | {"commit": True})
        self.assertTrue(lost.get("stale") or lost.get("conflict"), lost)
        self.assertFalse(lost["ok"])
        shown = self.book({"action": "show"})
        self.assertEqual(shown["items"]["door_knobs"]["price"], 20.0)
        self.assertEqual(shown["items"]["lvp"]["price_source"], "default")

    def test_commit_rechecks_the_revision_inside_the_locked_write(self):
        base = self.book({"action": "show"})["revision"]
        args = {"action": "set", "base_revision": base, "updates": [{"key": "door_knobs", "price": 20}]}
        real = state.update

        def racing(key, decide):
            state.put(key, {"items": {"lvp": {"price": 4.5}}})
            return real(key, decide)

        with patch.object(state, "update", side_effect=racing):
            raced = self.book(args | {"commit": True})
        self.assertTrue(raced["conflict"], raced)
        self.assertEqual(state.get(skills._rehab_price_book_key()), {"items": {"lvp": {"price": 4.5}}})


class SharedApproval(_Chat):
    """S08: showing, estimating and editing are separate; edits use the shared preview and approval."""

    EDITS = (
        {"action": "set", "updates": [{"key": "door_knobs", "price": 20}]},
        {"action": "set_tiers", "tier_updates": {"medium": {"per_sqft": 30}}},
        {"action": "reset", "keys": ["door_knobs"]},
        {"action": "complete_interview"},
        {"action": "skip_interview"},
    )

    def turn(self, text: str, task: str, **extra) -> dict:
        return {"operator_id": "op-a", "conversation_id": "c1", "channel_id": "roma", "task_id": task,
                "text": text, **extra}

    def commit(self, tool, args: dict, turn: dict) -> dict:
        """The runner's own commit step: once per preview, rechecked against what was approved."""
        with skills.trusted_turn(turn):
            if hasattr(runner, "_run_commit"):
                return json.loads(runner._run_commit(tool, dict(args), turn, agent=self.roma)[0])
            saved = tool.run(dict(args))
        jobs.consume_write_approval(turn, tool.name, args)
        return saved

    def test_show_my_rehab_price_book_is_a_read_not_a_held_estimate(self):
        tool = self.tools["rehab_price_book"]
        heard = "Show my rehab price book"
        self.assertEqual(runner._permission(tool, {"action": "show"}, self.turn(heard, "t1"), heard, ""), "")
        estimate = self.tools["rehab_estimator"]
        self.assertTrue(runner._permission(estimate, {"address": ADDRESS}, self.turn(heard, "t1"), heard, ""))

    def test_each_edit_is_recorded_as_a_preview_and_commits_only_after_a_later_yes(self):
        tool = self.tools["rehab_price_book"]
        for edit in self.EDITS:
            with self.subTest(action=edit["action"]):
                state._mem.clear()
                if edit["action"] == "reset":
                    self.assertTrue(self.save("set", updates=[{"key": "door_knobs", "price": 20}])["committed"])
                base = self.book({"action": "show"})["revision"]
                args = edit | {"base_revision": base}
                ask = self.turn(f"Change my price book: {edit['action']}", "t1")
                self.assertEqual(runner._permission(tool, dict(args), ask, ask["text"], ""), "")
                with skills.trusted_turn(ask):
                    out, error = skills.run_tool(tool, args)
                self.assertFalse(error)
                jobs.record_preview(ask, tool.name, args, out)
                question = asked(ask)
                self.assertRegex(question["text"], r"^Save \d+ price changes?: .+\?$")
                self.assertNotIn("DataSift", question["text"])
                commit = args | {"commit": True}
                same_turn = runner._permission(tool, dict(commit), ask, "yes", "")
                self.assertIn("earlier turn", same_turn)
                refused = self.turn("no, don't save that", "t2")
                self.assertIn("not to save", runner._permission(tool, dict(commit), refused, refused["text"], ""))
                unasked = self.turn("yes, save it", "t3")
                self.assertTrue(runner._permission(tool, dict(commit), unasked, unasked["text"], ""))
                yes = self.turn("yes, save it", "t4", answering=question)
                self.assertEqual(runner._permission(tool, dict(commit), yes, yes["text"], ""), "")
                saved = self.commit(tool, commit, yes)
                self.assertTrue(saved["committed"], saved)
                self.assertEqual(saved["reviewer"], "op-a")
                again = self.turn("yes", "t5")
                if not runner._permission(tool, dict(commit), again, "yes", ""):
                    # The once-only journal hands back the first result instead of saving twice.
                    self.assertEqual(self.commit(tool, commit, again), saved)
                self.assertEqual(self.book({"action": "show"})["revision"], saved["revision"])

    def test_a_stale_preview_cannot_be_approved_into_a_save(self):
        tool = self.tools["rehab_price_book"]
        base = self.book({"action": "show"})["revision"]
        args = {"action": "set", "base_revision": base, "updates": [{"key": "door_knobs", "price": 20}]}
        ask = self.turn("set door knobs to $20", "t1")
        with skills.trusted_turn(ask):
            jobs.record_preview(ask, tool.name, args, skills.run_tool(tool, args)[0])
        question = asked(ask)
        self.save("set", updates=[{"key": "lvp", "price": 4.5}])
        yes = self.turn("yes", "t2", answering=question)
        self.assertEqual(runner._permission(tool, args | {"commit": True}, yes, "yes", ""), "")
        stale = self.commit(tool, args | {"commit": True}, yes)
        self.assertFalse(stale["ok"], stale)
        self.assertEqual(self.book({"action": "show"})["items"]["door_knobs"]["price_source"], "default")

    def test_teammates_and_read_only_turns_can_show_but_never_edit(self):
        tool = self.tools["rehab_price_book"]
        base = self.book({"action": "show"})["revision"]
        args = {"action": "set", "base_revision": base, "updates": [{"key": "door_knobs", "price": 20}]}
        for extra in ({"delegated": True}, {"read_only": True}, {"handed_off_by": "atlas"}, {"operator_id": ""}):
            with self.subTest(extra=extra):
                turn = self.turn("set door knobs to $20", "t1", **extra)
                shown = runner._permission(tool, {"action": "show"}, turn, "show my prices", "")
                # A private investigation stays on navigation and unmetered account reads.
                self.assertEqual(bool(shown), bool(extra.get("read_only")))
                self.assertTrue(runner._permission(tool, dict(args), turn, turn["text"], ""))
                with skills.trusted_turn(turn):
                    self.assertTrue(tool.run({"action": "show"})["ok"])
                    self.assertFalse(tool.run(args)["ok"])
                    self.assertFalse(tool.run(args | {"commit": True})["ok"])
        self.assertEqual(self.book({"action": "show"})["revision"], base)

    def test_the_shared_guard_still_ignores_an_arbitrary_preview_flag(self):
        self.assertFalse(jobs._is_preview_result({"ok": True, "preview": True}))
        self.assertTrue(jobs._is_preview_result({"ok": True, "commit": False, "risk": "low"}))


class SavedPrices(_Chat):
    """The operator's prices reach every line, total and example, and each repair is counted once."""

    ROOF = {"roof": "needs_replacement"}

    def offer(self, rehab_out: dict) -> dict:
        return deal_packet.offer({}, rehab_out, arv=200000)

    def check_roof(self, out: dict, roof: int, everything: int, offer: int):
        cap = out["capex_costs"]
        line = next(r for r in cap["lines"] if r["key"] == "roof")
        self.assertEqual((line["baseline_mid"], cap["add_on_total"], cap["catalog_total"]), (roof, roof, everything))
        self.assertEqual([r["dollars"] for r in out["rehab_plan"]["added"]], [roof])
        self.assertEqual(out["interior_plus_capex_add_on"], 27500 + roof)
        numbers = self.offer(out)
        self.assertEqual(numbers["rough_mao_all_capex"], offer)
        self.assertEqual(numbers["rough_mao"], 200000 * 0.7 - 15000 - 27500 - roof)
        # Unknown systems stay possible costs. They are in no total but the everything one.
        self.assertEqual({r["label"] for r in out["rehab_plan"]["possible"]},
                         {"HVAC", "Water heater", "Plumbing", "Electrical", "Junk"})

    def test_a_replacement_uses_the_saved_roof_price_everywhere(self):
        self.check_roof(self.estimate(capex=self.ROOF), 12000, 36350, 61150)
        self.assertTrue(self.save("set", updates=[{"key": "capex_roof", "price": 23000}])["committed"])
        self.check_roof(self.estimate(capex=self.ROOF), 23000, 47350, 50150)

    def test_the_record_and_the_operator_reach_the_same_totals(self):
        self.save("set", updates=[{"key": "capex_roof", "price": 23000}])
        record = {"uuid": "rec-1", "address": ADDRESS}
        fields = {"Roof Condition": "Needs Replacement"}
        status = {k: "unknown" for k in rehab.CAPEX_KEYS} | self.ROOF
        module = skills._load_module(self.roma.skills_dir / "rehab-estimator" / "scripts" / "rehab.py")
        with patch.object(client.Account, "find_record", return_value=[record]), \
                patch.object(client.Account, "record", return_value={}), \
                patch.object(client.Account, "record_notes", return_value=[]), \
                patch.object(client.Account, "add_note", return_value={"commit": False}), \
                patch.object(module, "_list_record_photos", return_value={}), \
                patch.object(module, "_capex_from_crm", return_value=(
                    status, {"fields": fields, "general": {}}, ["custom_fields"], {})):
            self.check_roof(self.estimate(), 23000, 47350, 50150)
            both = self.estimate(capex=self.ROOF)
            self.check_roof(both, 23000, 47350, 50150)
            self.assertIn("Extras already in all three: $23,000", both["board_note"])
            good = self.estimate(capex={"roof": "good"})
        self.assertEqual((good["capex_costs"]["add_on_total"], good["rehab_plan"]["added"]), (0, []))
        self.assertEqual([r["key"] for r in good["rehab_plan"]["left_off"]], ["roof"])

    def test_the_empty_record_example_uses_saved_prices(self):
        self.save("set", updates=[{"key": "capex_roof", "price": 23000}])
        out = self.estimate()
        self.assertEqual(out["rehab_plan"]["capex_example"]["total"], 47350)
        self.assertEqual(out["capex_costs"]["add_on_total"], 0)

    def test_custom_and_site_prices_follow_the_book_and_defaults_hold(self):
        ask = {"mode": "both", "dimensions": {"lines": {"lvp": 100}, "skip_lumps": True}, "photo_notes": "There is a pool"}
        for lvp, pool in ((385, 8500), (770, 12000)):
            with self.subTest(lvp=lvp):
                out = self.estimate(**ask)
                lines = {r["key"]: r["total"] for r in out["custom_sow"]["lines"]}
                self.assertEqual((lines["lvp"], lines["pool_resurface"]), (lvp, pool))
                extras = out["site_extras"]
                # The custom scope already prices the pool, so nothing more is added to it.
                self.assertEqual((extras["add_on_total"], extras["add_to_custom_total"]), (pool, 0))
                self.assertIn("count it once", rehab._digest(out))
            if lvp == 385:
                self.save("set", updates=[{"key": "lvp", "price": 7}, {"key": "extra_pool", "price": 12000}])

    def test_a_price_per_foot_or_each_becomes_the_whole_line_it_stands_for(self):
        default = rehab._line("light_fixtures", 1, book=pb.merge_price_book(None))
        self.assertEqual((default["total"], default["price_source"]), (1000, "default"))
        for key, price, line, total in (("light_fixtures", 150, "light_fixtures", 1500),
                                        ("kitchen_cabinets", 250, "kitchen_cabinets_lg", 5000),
                                        ("paint_walls_ceil_trim", 3.5, "paint", 1)):
            with self.subTest(key=key):
                book = pb.merge_price_book(pb.plan_set_items(None, [{"key": key, "price": price}])["next_overrides"])
                row = rehab._line(line, 1, book=book)
                self.assertEqual((row["total"], row["price_source"]), (total, "your price"))

    def test_a_saved_price_in_another_unit_is_never_multiplied_or_hidden(self):
        plan = pb.plan_set_items(None, [{"key": "lvp", "price": 5, "unit": "per_lf"}])
        row = rehab._line("lvp", 100, book=pb.merge_price_book(plan["next_overrides"]))
        self.assertEqual(row["total"], 385)
        self.assertIn("per lf", row["price_source"])
        self.assertEqual(plan["changes"][0]["unit"], "per_lf")

    def test_every_mapped_price_exists_in_the_book(self):
        items = pb.load_defaults()["items"]
        named = {k for keys, _ in pb.CUSTOM_PRICES.values() for k in keys}
        named |= {k for table in (pb.CAPEX_PRICES, pb.SITE_EXTRA_PRICES) for keys in table.values() for k in keys}
        self.assertEqual(named - set(items), set())
        self.assertEqual(set(pb.CUSTOM_PRICES) - set(rehab.CUSTOM_COSTS), set())
        self.assertEqual(set(pb.CAPEX_PRICES), set(rehab.CAPEX_KEYS))
        self.assertEqual(set(pb.SITE_EXTRA_PRICES), set(rehab.SITE_EXTRAS))


class Labels(_Chat):
    """What a report says it did is what it did."""

    def test_note_digest_and_pdf_show_the_terms_used(self):
        from fpdf import FPDF

        def pdf(numbers, out):
            with patch.object(FPDF, "output"), patch.object(FPDF, "cell", autospec=True) as cells, \
                    patch.object(FPDF, "multi_cell", autospec=True) as paragraphs:
                deal_packet.render_pdf(Path(self.packets) / "r.pdf", address=ADDRESS, mode="full", numbers=numbers,
                                       comps={}, rehab=out, buyers=None)
            return " ".join(str(c.args[3]) for m in (cells, paragraphs) for c in m.call_args_list if len(c.args) > 3)

        self.packets = deal_packet.CACHE
        self.save("set", updates=[{"key": "mao_arv_pct", "price": 0.8}, {"key": "contingency_pct", "price": 0.15}])
        for capex, offer in ((None, 116250), ({"roof": "needs_replacement"}, 104250)):
            with self.subTest(capex=capex):
                out = self.estimate(**({"capex": capex} if capex else {}))
                numbers = deal_packet.offer({}, out, arv=200000)
                self.assertEqual((out["recommended_buffered"], numbers["rough_mao"]), (28750, offer))
                board, report = deal_packet.note(ADDRESS, "quick", numbers, None), pdf(numbers, out)
                for name, text in (("board", board), ("pdf", report), ("rehab note", out["board_note"])):
                    with self.subTest(medium=name):
                        self.assertIn("80%", text)
                        self.assertIn("15% contingency", text)
                        self.assertIn(f"${offer:,}", text)
                        self.assertNotIn("70%", text)
                digest = rehab._digest(out)
                self.assertIn("15% contingency", digest)
                self.assertNotIn("1.10", digest)
                if capex:
                    self.assertIn("$12,000 CapEx already included", board)
                    self.assertIn("The CapEx below is not in them", report)
                    self.assertIn("plus the $12,000 of extras below", out["board_note"])
                else:
                    self.assertIn("No CapEx is in them", report)
                    self.assertIn("No extras are in it", out["board_note"])


class BadPrices(_Chat):
    """A number that can't be a price stops at validation. Confirming an outlier doesn't let it through."""

    def test_nothing_invalid_previews_or_saves(self):
        before = self.book({"action": "show"})["revision"]
        bad = [-25, "-25", "NaN", float("nan"), "Infinity", float("inf"), "-inf", "abc", "", [5], {"a": 1}, True]
        edits = [{"action": "set_tiers", "tier_updates": {"medium": {"per_sqft": v}}} for v in bad]
        for v in bad:
            edits += [{"action": "set", "updates": [u]} for u in (
                {"key": "lvp", "price": v}, {"key": "lvp", "material": v, "labor": 2}, {"key": "lvp", "material": 2, "labor": v},
                {"key": "lvp", "price": 3.5, "ref_qty": v}, {"key": "wholesale_fee", "price": v},
                {"key": "my_item", "add_custom": True, "price": v}, {"key": "my_item", "add_custom": True, "price": 5, "ref_qty": v})]
        edits += [{"action": "set", "updates": [u]} for u in (
            {"key": "lvp", "price": 3.5, "ref_qty": -90000}, {"key": "lvp", "price": 3.5, "ref_qty": 0}, {"key": "lvp"},
            {"key": "lvp", "price": 3.5, "unit": "per_acre"}, {"key": "mao_arv_pct", "price": 80})]
        for edit in edits:
            for commit in (False, True):
                with self.subTest(edit=str(edit), commit=commit):
                    out = self.book(edit | {"base_revision": before, "force_outlier": True, "commit": commit})
                    self.assertIs(out["ok"], False)
                    self.assertTrue(out["error"])
                    self.assertNotIn("writes", out)
        self.assertEqual(self.book({"action": "show"})["revision"], before)
        self.assertEqual(state._mem, {})

    def test_numeric_strings_still_work(self):
        self.save("set", updates=[{"key": "lvp", "price": "4.25"}])
        self.assertEqual(self.book({"action": "show"})["items"]["lvp"]["price"], 4.25)


class OneAccount(_Chat):
    """A preview belongs to the DataSift account it was made on."""

    EDIT = {"action": "set", "updates": [{"key": "door_knobs", "price": 20}]}

    def knobs(self) -> float:
        return self.book({"action": "show"})["items"]["door_knobs"]["price"]

    def test_a_preview_cannot_be_saved_to_another_account_or_none(self):
        args = self.EDIT | {"base_revision": self.book({"action": "show"})["revision"]}
        self.assertTrue(self.book(args)["ok"])
        for key in ("synthetic-account-b", ""):
            with self.subTest(key=key), patch.dict(os.environ, {"DATASIFT_API_KEY": key}):
                refused = self.book(args | {"commit": True, "account_id": "synthetic-account-a"})
                self.assertIs(refused["ok"], False)
                self.assertNotIn("synthetic-account", json.dumps(refused))
                self.assertEqual(self.knobs(), 15)
        self.assertEqual(state._mem, {})
        self.assertTrue(self.book(args | {"commit": True})["committed"])
        self.assertEqual(self.knobs(), 20)

    def test_the_approved_save_is_retired_when_the_account_changes(self):
        tool = self.tools["rehab_price_book"]
        args = self.EDIT | {"base_revision": self.book({"action": "show"})["revision"]}
        ask = {"operator_id": "op-a", "conversation_id": "c9", "channel_id": "roma", "task_id": "t1", "text": "Set knobs to $20"}
        with skills.trusted_turn(ask):
            jobs.record_preview(ask, tool.name, args, skills.run_tool(tool, args)[0])
        yes, commit = ask | {"task_id": "t2", "text": "yes, save it", "answering": asked(ask)}, args | {"commit": True}
        self.assertEqual(runner._permission(tool, dict(commit), yes, yes["text"], ""), "")
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "synthetic-account-b"}), skills.trusted_turn(yes):
            out, failed = runner._run_commit(tool, dict(commit), yes, agent=self.roma)
        self.assertTrue(failed)
        self.assertRegex(out, r"Nothing was (saved|sent)")
        self.assertEqual(self.knobs(), 15)
        # Back on the first account, the old yes is spent. It needs a new preview.
        later = ask | {"task_id": "t3", "text": "yes"}
        self.assertTrue(runner._permission(tool, dict(commit), later, "yes", ""))


class SameAssignment(_Chat):
    """The price book is part of rehab-estimator: same switch, same write setting, same fingerprint."""

    def assigned(self, **settings):
        base = self.roma.assignments.get("rehab-estimator") or {}
        return dataclasses.replace(self.roma, assignments={**self.roma.assignments, "rehab-estimator": {**base, **settings}})

    def test_disabled_read_only_and_enabled(self):
        off = {t.name for t in skills.tools_for(self.assigned(enabled=False))}
        self.assertFalse(off & {"rehab_estimator", "rehab_price_book"})
        edit = {"action": "set", "updates": [{"key": "door_knobs", "price": 20}]}
        for writes in (False, True):
            with self.subTest(writes=writes), skills.trusted_turn({"operator_id": "op-a"}):
                tool = next(t for t in skills.tools_for(self.assigned(enabled=True, writes=writes)) if t.name == "rehab_price_book")
                args = edit | {"base_revision": tool.run({"action": "show"})["revision"]}
                self.assertTrue(tool.run(args)["ok"])
                saved = tool.run(args | {"commit": True})
                self.assertIs(bool(saved.get("committed")), writes, saved)
        self.assertEqual(self.book({"action": "show"})["items"]["door_knobs"]["price"], 20)

    def test_changing_the_price_book_tool_changes_the_fingerprint(self):
        from app import fingerprint

        whole = fingerprint.adapter("rehab-estimator")
        with patch.dict(skills._COMPANIONS, {"rehab-estimator": ()}):
            without = fingerprint.adapter("rehab-estimator")
        self.assertNotEqual(whole, without)


class InstalledCopy(_Chat):
    """The copies Roma really runs, through the normal adapter."""

    def test_installed_underwrite_takes_the_saved_prices_and_drops_an_old_estimate(self):
        self.roma = load_agents()["roma"]
        self.tools = {t.name: t for t in skills.tools_for(self.roma)}
        deal_packet.save(ADDRESS, "comps", {"ok": True, "subject": {"formatted": ADDRESS}, "arv": {"anchor_value": 200000}})
        ask = {"address": ADDRESS, "arv": 200000, "spend_usage": False, "buyers": False, "post": False}

        def run():
            with skills.trusted_turn({"operator_id": "op-a"}):
                return self.tools["underwrite"].run(ask)

        first, again = run(), run()
        self.assertTrue(first.get("ok"), first.get("error"))
        self.assertEqual((first["offer"]["amount"], again["rehab_from_cache"]), (97500, True))
        self.save("set", updates=[{"key": "wholesale_fee", "price": 25000}])
        changed = run()
        self.assertEqual((changed["offer"]["amount"], changed["rehab_from_cache"]), (87500, False))
        self.assertNotEqual(changed["price_revision"], first["price_revision"])


class TestRehabPriceBook(unittest.TestCase):
    def test_empty_price_book_is_uncalibrated_and_identical(self) -> None:
        book = pb.merge_price_book(None)
        self.assertFalse(book["calibrated"])
        self.assertTrue(book["interview_needed"])
        self.assertEqual(book["tiers"]["lipstick"]["per_sqft"], 15.0)
        self.assertEqual(book["tiers"]["medium"]["per_sqft"], 25.0)
        self.assertEqual(book["tiers"]["full_gut"]["per_sqft"], 50.0)

        rows_default = rehab._scenario_block(1440, 250_000)
        rows_book = rehab._scenario_block(1440, 250_000, book=book)
        for a, b in zip(rows_default, rows_book, strict=True):
            self.assertEqual(a["base"], b["base"])
            self.assertEqual(a["buffered"], b["buffered"])
            self.assertEqual(a["mao"], b["mao"])

    def test_set_item_all_in_and_material_labor_split(self) -> None:
        plan = pb.plan_set_items(
            None,
            [
                {"key": "door_knobs", "price": 22.0, "includes_labor": True},
                {"key": "lvp", "material": 2.25, "labor": 1.75},
            ],
            reviewer="tyler",
            source="interview",
        )
        self.assertTrue(plan["ok"])
        book = pb.merge_price_book(plan["next_overrides"])
        self.assertTrue(book["calibrated"])
        self.assertEqual(book["items"]["door_knobs"]["price"], 22.0)
        self.assertEqual(book["items"]["door_knobs"]["price_source"], "your price")
        self.assertEqual(book["items"]["lvp"]["price"], 4.0)
        self.assertEqual(book["items"]["lvp"]["material"], 2.25)
        self.assertEqual(book["items"]["lvp"]["labor"], 1.75)

    def test_outlier_guard_blocks_until_forced(self) -> None:
        blocked = pb.plan_set_items(None, [{"key": "door_knobs", "price": 100.0}])
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["needs_outlier_confirm"])

        allowed = pb.plan_set_items(None, [{"key": "door_knobs", "price": 100.0}], force_outlier=True)
        self.assertTrue(allowed["ok"])

    def test_add_custom_item(self) -> None:
        plan = pb.plan_set_items(
            None,
            [
                {
                    "key": "smart_thermostat",
                    "add_custom": True,
                    "label": "Smart thermostat",
                    "category": "hvac",
                    "unit": "per_unit",
                    "price": 275.0,
                }
            ],
        )
        self.assertTrue(plan["ok"])
        book = pb.merge_price_book(plan["next_overrides"])
        self.assertIn("smart_thermostat", book["items"])
        self.assertEqual(book["items"]["smart_thermostat"]["price"], 275.0)
        self.assertEqual(book["items"]["smart_thermostat"]["price_source"], "your price")

    def test_tier_derivation_from_selected_items(self) -> None:
        # Paint ($2.50 * 1500 = $3,750) + cleanup_light ($1,000 * 1) = $4,750 / 1500 = $3.17/sqft
        plan = pb.plan_set_tiers(
            None,
            {"lipstick": {"items": ["paint_walls_ceil_trim", "cleanup_light"]}},
        )
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["preview"]["lipstick"]["new_per_sqft"], 3.17)

    def test_deal_defaults_override_scenario_math(self) -> None:
        plan = pb.plan_set_items(
            None,
            [
                {"key": "contingency_pct", "price": 0.15},
                {"key": "wholesale_fee", "price": 20000},
            ],
        )
        self.assertTrue(plan["ok"])
        book = pb.merge_price_book(plan["next_overrides"])
        rows = rehab._scenario_block(1000, 200_000, book=book)
        med = next(r for r in rows if r["scenario"] == "medium")
        self.assertEqual(med["base"], 25_000)
        self.assertEqual(med["buffered"], 28_750)  # 25000 * 1.15
        self.assertEqual(med["mao"], 91_250)  # 200000*0.70 - 28750 - 20000

    def test_interview_needed_clears_on_complete_or_skip(self) -> None:
        self.assertTrue(pb.interview_needed({}))
        self.assertFalse(pb.interview_needed({"interview_completed": True}))
        self.assertFalse(pb.interview_needed({"interview_skipped": True}))

    def test_reset_and_snapshot(self) -> None:
        plan = pb.plan_set_items(None, [{"key": "door_knobs", "price": 20.0}])
        book = pb.merge_price_book(plan["next_overrides"])
        snap = pb.snapshot(book)
        self.assertIn("door_knobs", snap["overridden_items"])

        rst = pb.plan_reset(plan["next_overrides"], ["door_knobs"])
        self.assertTrue(rst["ok"])
        book2 = pb.merge_price_book(rst["next_overrides"])
        self.assertEqual(book2["items"]["door_knobs"]["price"], 15.0)
        self.assertEqual(book2["items"]["door_knobs"]["price_source"], "default")


class PriceCounts(SharedApproval):
    """R08: a yes counts the rows that actually change, and a mismatch saves nothing."""

    def preview(self, edit: dict, task: str = "t1"):
        tool = self.tools["rehab_price_book"]
        args = edit | {"base_revision": self.book({"action": "show"})["revision"]}
        ask = self.turn("Preview changes to rehab prices.", task)
        with skills.trusted_turn(ask):
            out, error = skills.run_tool(tool, args)
        self.assertFalse(error, out)
        jobs.record_preview(ask, tool.name, args, out)
        return tool, args, asked(ask)

    def answer(self, tool, args, question, reply: str, task: str = "t2"):
        yes = self.turn(reply, task, answering=question)
        commit = args | {"commit": True}
        denied = runner._permission(tool, dict(commit), yes, reply, "")
        if not denied:
            return denied, self.commit(tool, commit, yes)
        return denied, None

    def test_one_tier_three_tiers_and_a_mismatch(self):
        one = {"action": "set_tiers", "tier_updates": {"medium": {"per_sqft": 30}}}
        tool, args, question = self.preview(one)
        self.assertEqual(question["text"], "Save 1 price change: medium $25 to $30?")
        denied, saved = self.answer(tool, args, question, "Yes, save 1 price.")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)
        self.assertEqual(self.book({"action": "show"})["tiers"]["medium"]["per_sqft"], 30.0)

        state._mem.clear()
        three = {"action": "set_tiers", "tier_updates": {
            "medium": {"per_sqft": 36}, "full_gut": {"per_sqft": 60}, "lipstick": {"per_sqft": 18}}}
        tool, args, question = self.preview(three)
        self.assertEqual(question["text"],
                         "Save 3 price changes: lipstick $15 to $18, medium $25 to $36 and full gut $50 to $60?")
        for reply in ("Yes, save 1 price.", "Yes, save one price.", "Yes, save both."):
            with self.subTest(reply=reply):
                denied, saved = self.answer(tool, args, question, reply, task=reply)
                self.assertTrue(denied)
                self.assertIsNone(saved)
                shown = self.book({"action": "show"})["tiers"]
                self.assertEqual((shown["medium"]["per_sqft"], shown["lipstick"]["per_sqft"], shown["full_gut"]["per_sqft"]),
                                 (25.0, 15.0, 50.0))
        denied, saved = self.answer(tool, args, question, "yes", task="t9")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)
        shown = self.book({"action": "show"})["tiers"]
        self.assertEqual((shown["lipstick"]["per_sqft"], shown["medium"]["per_sqft"], shown["full_gut"]["per_sqft"]),
                         (18.0, 36.0, 60.0))

    def test_item_edits_and_resets_count_the_rows_that_change(self):
        items = {"action": "set", "updates": [{"key": "door_knobs", "price": 20}, {"key": "lvp", "price": 4.5}]}
        tool, args, question = self.preview(items)
        self.assertGreater(int(question["text"].split()[1]), 2, question["text"])
        self.assertIn("door knobs $15 to $20", question["text"])
        self.assertIn("lvp $", question["text"])
        denied, _ = self.answer(tool, args, question, "Yes, save 1 price.")
        self.assertTrue(denied)
        self.assertEqual(self.book({"action": "show"})["items"]["door_knobs"]["price_source"], "default")
        denied, saved = self.answer(tool, args, question, "yes", task="t3")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)

        reset = {"action": "reset", "keys": ["door_knobs", "lvp"]}
        tool, args, question = self.preview(reset, task="t4")
        self.assertGreater(int(question["text"].split()[1]), 2, question["text"])
        self.assertIn("door knobs $20 back to $15", question["text"])
        denied, _ = self.answer(tool, args, question, "Yes, save 1 price.", task="t5")
        self.assertTrue(denied)
        self.assertEqual(self.book({"action": "show"})["items"]["door_knobs"]["price"], 20.0)
        denied, saved = self.answer(tool, args, question, "yes", task="t6")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)
        self.assertEqual(self.book({"action": "show"})["items"]["door_knobs"]["price_source"], "default")

        self.assertTrue(self.save("set_tiers", tier_updates={"lipstick": {"per_sqft": 18}})["committed"])
        tool, args, question = self.preview({"action": "reset", "keys": "all"}, task="one")
        self.assertEqual(question["text"], "Save 1 price change: lipstick $18 back to $15?")
        denied, saved = self.answer(tool, args, question, "Yes, save 1 price.", task="one-yes")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)
        self.assertEqual(self.book({"action": "show"})["tiers"]["lipstick"]["per_sqft"], 15.0)

        self.assertTrue(self.save("set_tiers", tier_updates={
            "lipstick": {"per_sqft": 18}, "medium": {"items": ["door_knobs"], "per_sqft": 25}})["committed"])
        before = self.book({"action": "show"})["tiers"]
        self.assertEqual(before["medium"]["items"], ["door_knobs"])
        tool, args, question = self.preview({"action": "reset", "keys": "all"}, task="mix")
        self.assertGreater(int(question["text"].split()[1]), 1, question["text"])
        self.assertIn("lipstick $18 back to $15", question["text"])
        self.assertRegex(question["text"].lower(), r"recipe|item|door knobs")
        denied, saved = self.answer(tool, args, question, "Yes, save 1 price.", task="mix-no")
        self.assertTrue(denied)
        self.assertIsNone(saved)
        self.assertEqual(self.book({"action": "show"})["tiers"]["medium"]["items"], ["door_knobs"])
        self.assertEqual(self.book({"action": "show"})["tiers"]["lipstick"]["per_sqft"], 18.0)
        tool, args, question = self.preview({"action": "reset", "keys": "all"}, task="mix-again")
        denied, saved = self.answer(tool, args, question, "yes", task="mix-yes")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)
        after = self.book({"action": "show"})["tiers"]
        self.assertEqual(after["lipstick"]["per_sqft"], 15.0)
        self.assertEqual(len(after["medium"]["items"]), 12)

        self.assertTrue(self.save("set_tiers", tier_updates={"medium": {"items": ["door_knobs"], "per_sqft": 25}})["committed"])
        tool, args, question = self.preview({"action": "reset", "keys": ["medium"]}, task="part")
        self.assertRegex(question["text"].lower(), r"recipe|item|door knobs")
        self.assertNotIn("$25 back to $25", question["text"])
        denied, saved = self.answer(tool, args, question, "yes", task="part-yes")
        self.assertFalse(denied, denied)
        self.assertEqual(len(self.book({"action": "show"})["tiers"]["medium"]["items"]), 12)

        self.save("set", updates=[{"key": "door_knobs", "price": 20}, {"key": "lvp", "price": 4.5}])
        tool, args, question = self.preview({"action": "reset", "keys": "all"}, task="t7")
        self.assertRegex(question["text"], r"^Save \d+ price changes?: ")
        self.assertGreater(int(question["text"].split()[1]), 1)
        denied, _ = self.answer(tool, args, question, "Yes, save 1 price.", task="t8")
        self.assertTrue(denied)
        self.assertEqual(self.book({"action": "show"})["items"]["door_knobs"]["price"], 20.0)

    def qty(self) -> float:
        saved = state.get(skills._rehab_price_book_key()) or {}
        return float((saved.get("items") or {}).get("door_knobs", {}).get("ref_qty") or 10)

    def test_quantity_and_other_inputs_count_even_when_the_dollars_stay_flat(self):
        mixed = {"action": "set", "updates": [{"key": "door_knobs", "price": 15, "ref_qty": 40}, {"key": "lvp", "price": 4.5}]}
        tool, args, question = self.preview(mixed)
        self.assertGreater(int(question["text"].split()[1]), 1, question["text"])
        self.assertIn("lvp $", question["text"])
        self.assertRegex(question["text"].lower(), r"quantity|40")
        self.assertIn("per unit", question["text"].lower())
        denied, saved = self.answer(tool, args, question, "Yes, save 1 price.")
        self.assertTrue(denied)
        self.assertIsNone(saved)
        self.assertEqual(self.qty(), 10)
        self.assertEqual(self.book({"action": "show"})["items"]["lvp"]["price"], 3.5)
        denied, saved = self.answer(tool, args, question, "yes", task="mix-yes")
        self.assertFalse(denied, denied)
        self.assertTrue(saved["committed"], saved)
        self.assertEqual(self.qty(), 40)
        self.assertEqual(self.book({"action": "show"})["items"]["lvp"]["price"], 4.5)
        revision = saved["revision"]
        again = self.turn("yes", "mix-again")
        if not runner._permission(tool, args | {"commit": True}, again, "yes", ""):
            self.assertEqual(self.commit(tool, args | {"commit": True}, again), saved)
        self.assertEqual(self.book({"action": "show"})["revision"], revision)

        tool, args, question = self.preview({"action": "reset", "keys": "all"}, task="reset")
        self.assertGreater(int(question["text"].split()[1]), 1, question["text"])
        self.assertRegex(question["text"].lower(), r"quantity|40")
        denied, saved = self.answer(tool, args, question, "Yes, save 1 price.", task="reset-no")
        self.assertTrue(denied)
        self.assertEqual(self.qty(), 40)
        denied, saved = self.answer(tool, args, question, "yes", task="reset-yes")
        self.assertFalse(denied, denied)
        self.assertEqual(self.qty(), 10)

        state._mem.clear()
        qty_only = {"action": "set", "updates": [{"key": "door_knobs", "price": 15, "ref_qty": 40}]}
        tool, args, question = self.preview(qty_only, task="qty")
        self.assertNotIn("$15 to $15", question["text"])
        self.assertRegex(question["text"].lower(), r"quantity 10 .* 40")
        denied, saved = self.answer(tool, args, question, "yes", task="qty-yes")
        self.assertFalse(denied, denied)
        self.assertEqual(self.qty(), 40)

        same = self.book({"action": "show"})
        noop = self.book({"action": "set", "base_revision": same["revision"],
                          "updates": [{"key": "door_knobs", "price": 15, "ref_qty": 40}]})
        self.assertFalse(noop.get("ok"), noop)
        self.assertEqual(self.book({"action": "show"})["revision"], same["revision"])

        tool, args, question = self.preview({"action": "set", "updates": [{"key": "lvp", "price": 4.5}]}, task="stale")
        self.save("set", updates=[{"key": "wholesale_fee", "price": 25000}])
        denied, stale = self.answer(tool, args, question, "yes", task="stale-yes")
        self.assertFalse(denied, denied)
        self.assertFalse(stale["ok"], stale)
        self.assertEqual(self.qty(), 40)

    def stored_item(self, key: str) -> dict:
        saved = state.get(skills._rehab_price_book_key()) or {}
        custom = (saved.get("custom_items") or {}).get(key)
        if isinstance(custom, dict):
            return custom
        return dict((self.book({"action": "show"}).get("items") or {}).get(key) or {})

    def test_a_new_item_preview_shows_the_inputs_that_will_be_stored(self):
        questions = []
        for qty in (1, 40):
            state._mem.clear()
            edit = {"action": "set", "updates": [{
                "key": "smart_thermostat", "add_custom": True, "label": "Smart thermostat",
                "category": "hvac", "unit": "per_unit", "price": 275, "ref_qty": qty,
                "includes_labor": True}]}
            tool, args, question = self.preview(edit, task=f"new-{qty}")
            self.assertEqual(int(question["text"].split()[1]), 1, question["text"])
            self.assertNotIn("None", question["text"])
            self.assertIn("275", question["text"])
            self.assertRegex(question["text"].lower(), rf"quantity {qty}\b")
            self.assertIn("per unit", question["text"].lower())
            self.assertIn("including labor", question["text"].lower())
            questions.append(question["text"])
            denied, saved = self.answer(tool, args, question, "Yes, save 1 price.", task=f"new-yes-{qty}")
            self.assertFalse(denied, denied)
            stored = self.stored_item("smart_thermostat")
            self.assertEqual(float(stored["ref_qty"]), float(qty))
            self.assertEqual(float(stored["price"]), 275.0)
            self.assertEqual(stored["unit"], "per_unit")
            self.assertTrue(stored["includes_labor"])
        self.assertNotEqual(*questions)

        state._mem.clear()
        tool, args, question = self.preview({"action": "set", "updates": [{
            "key": "smart_thermostat", "add_custom": True, "label": "Smart thermostat",
            "category": "hvac", "unit": "per_unit", "price": 275, "ref_qty": 40,
            "includes_labor": True}]}, task="qty-edit")
        self.answer(tool, args, question, "yes", task="qty-edit-yes")
        tool, args, question = self.preview({"action": "set", "updates": [{
            "key": "smart_thermostat", "price": 275, "ref_qty": 12}]}, task="qty-change")
        self.assertRegex(question["text"].lower(), r"quantity 40 .* 12")
        self.assertNotIn("None", question["text"])
        denied, saved = self.answer(tool, args, question, "yes", task="qty-change-yes")
        self.assertFalse(denied, denied)
        self.assertEqual(float(self.stored_item("smart_thermostat")["ref_qty"]), 12.0)

        tool, args, question = self.preview({"action": "set", "updates": [{
            "key": "door_knobs", "price": 15, "includes_labor": False}]}, task="labor")
        self.assertIn("including labor", question["text"].lower())
        self.assertIn("materials only", question["text"].lower())
        denied, saved = self.answer(tool, args, question, "yes", task="labor-yes")
        self.assertFalse(denied, denied)
        self.assertFalse(self.stored_item("door_knobs").get("includes_labor"))

        tool, args, question = self.preview({"action": "reset", "keys": ["smart_thermostat"]}, task="drop")
        self.assertRegex(question["text"].lower(), r"smart thermostat.*removed|removed.*smart thermostat")
        self.assertNotIn("None", question["text"])
        denied, saved = self.answer(tool, args, question, "yes", task="drop-yes")
        self.assertFalse(denied, denied)
        self.assertNotIn("smart_thermostat", (state.get(skills._rehab_price_book_key()) or {}).get("custom_items") or {})

    def test_a_custom_item_is_not_described_as_a_tier_because_of_its_key(self):
        for key in ("medium", "full_gut", "lipstick", "smart_thermostat"):
            shown = []
            for qty in (1, 40):
                state._mem.clear()
                edit = {"action": "set", "updates": [{
                    "key": key, "add_custom": True, "label": "Custom tile",
                    "category": "hvac", "unit": "per_unit", "price": 275, "ref_qty": qty,
                    "includes_labor": True}]}
                tool, args, question = self.preview(edit, task=f"{key}-{qty}")
                self.assertNotIn("None", question["text"])
                self.assertIn("275", question["text"])
                self.assertRegex(question["text"].lower(), rf"quantity {qty}\b")
                self.assertIn("per unit", question["text"].lower())
                self.assertIn("labor", question["text"].lower())
                shown.append(question["text"])
                denied, saved = self.answer(tool, args, question, "Yes, save 1 price.", task=f"{key}-yes-{qty}")
                self.assertFalse(denied, denied)
                self.assertTrue(saved["committed"])
                self.assertEqual(float(self.stored_item(key)["ref_qty"]), float(qty))
            self.assertNotEqual(*shown)

        tool, args, question = self.preview({"action": "set_tiers", "tier_updates": {"medium": {"per_sqft": 30}}}, task="tier")
        self.assertEqual(question["text"], "Save 1 price change: medium $25 to $30?")
        self.assertNotIn("quantity", question["text"].lower())

    def test_a_duplicate_yes_and_a_stale_preview_save_nothing_extra(self):
        edit = {"action": "set_tiers", "tier_updates": {"medium": {"per_sqft": 30}}}
        tool, args, question = self.preview(edit)
        denied, saved = self.answer(tool, args, question, "yes, save it")
        self.assertFalse(denied, denied)
        revision = saved["revision"]
        again = self.turn("yes", "t3")
        if not runner._permission(tool, args | {"commit": True}, again, "yes", ""):
            self.assertEqual(self.commit(tool, args | {"commit": True}, again), saved)
        self.assertEqual(self.book({"action": "show"})["revision"], revision)

        recipe = {"action": "set_tiers", "tier_updates": {"medium": {"items": ["door_knobs"], "per_sqft": 25}}}
        tool, args, question = self.preview(recipe, task="recipe")
        self.assertRegex(question["text"].lower(), r"item|recipe|inclusion|door[ _]knob|scope of work", question["text"])
        self.assertNotIn("$25 to $25", question["text"])
        denied, saved = self.answer(tool, args, question, "yes", task="recipe-yes")
        self.assertFalse(denied, denied)
        self.assertEqual(self.book({"action": "show"})["tiers"]["medium"]["items"], ["door_knobs"])

        self.assertTrue(self.save("complete_interview")["committed"])
        self.assertTrue(self.save("set_tiers", tier_updates={"lipstick": {"per_sqft": 18}})["committed"])
        tool, args, question = self.preview({"action": "reset", "keys": "all"}, task="interview")
        self.assertIn("interview", question["text"].lower())
        self.assertGreater(int(question["text"].split()[1]), 1, question["text"])
        denied, saved = self.answer(tool, args, question, "Yes, save 1 price.", task="interview-no")
        self.assertTrue(denied)
        self.assertIsNone(saved)
        shown = self.book({"action": "show"})
        self.assertEqual(shown["tiers"]["lipstick"]["per_sqft"], 18.0)
        self.assertTrue(shown.get("interview_completed") or shown.get("interview_needed") is False, shown)

        state._mem.clear()
        tool, args, question = self.preview(edit)
        self.save("set", updates=[{"key": "wholesale_fee", "price": 25000}])
        denied, stale = self.answer(tool, args, question, "yes", task="t4")
        self.assertFalse(denied, denied)
        self.assertFalse(stale["ok"], stale)
        self.assertEqual(self.book({"action": "show"})["tiers"]["medium"]["per_sqft"], 25.0)


class PriceContinuity(SharedApproval):
    """R07: a replaced key does not inherit or silently drop another connection's book."""

    def medium(self) -> float | str:
        result = self.estimate()
        if result.get("ok") is False:
            return "blocked"
        return next(row["ppsf"] for row in result["scenarios"] if row["scenario"] == "medium")

    def offer_amount(self):
        deal_packet.save(ADDRESS, "comps", {"ok": True, "subject": {"formatted": ADDRESS},
                                            "arv": {"anchor_value": 200000}})
        with skills.trusted_turn({"operator_id": "op-a"}):
            return self.tools["underwrite"].run({"address": ADDRESS, "arv": 200000, "spend_usage": False, "buyers": False})

    def test_replacing_the_key_holds_the_estimate_until_the_book_is_reconnected_or_restarted(self):
        self.assertTrue(self.save("set_tiers", tier_updates={"medium": {"per_sqft": 40}})["committed"])
        first = self.estimate()
        self.assertEqual(self.medium(), 40.0)
        cached = self.offer_amount()
        self.assertTrue(cached.get("ok"), cached)
        self.assertEqual(cached["price_revision"], first["price_revision"])
        held_offer = cached["offer"]["amount"]

        with patch.dict(os.environ, {"DATASIFT_API_KEY": "synthetic-replacement-for-the-same-operator"}):
            self.assertEqual(self.medium(), "blocked")
            blocked = self.offer_amount()
            self.assertFalse(blocked.get("ok"), blocked)
            self.assertIn("another connection", blocked.get("error", ""))
            self.assertNotIn("40", json.dumps(blocked))
            self.assertEqual(self.book({"action": "show"})["tiers"]["medium"]["per_sqft"], 25.0)
            spoken = self.turn("It's the same account, use the saved prices.", "t9")
            with skills.trusted_turn(spoken):
                still = self.tools["rehab_estimator"].run({"address": ADDRESS, "gla": 1000, "arv": 200000})
            self.assertFalse(still.get("ok"), still)
            started = self.save("use_starter")
            self.assertTrue(started["committed"], started)
            self.assertEqual(self.medium(), 25.0)
            restarted = self.offer_amount()
            self.assertTrue(restarted.get("ok"), restarted)
            self.assertNotEqual(restarted["offer"]["amount"], held_offer)

        self.assertEqual(self.medium(), 40.0)
        restored = self.offer_amount()
        self.assertTrue(restored.get("ok"), restored)
        self.assertEqual((restored["offer"]["amount"], restored["price_revision"]), (held_offer, first["price_revision"]))

    def test_a_different_account_keeps_its_own_book(self):
        for key, rate in (("synthetic-account-a", 40), ("synthetic-account-b", 35)):
            with patch.dict(os.environ, {"DATASIFT_API_KEY": key}):
                self.assertTrue(self.save("set_tiers", tier_updates={"medium": {"per_sqft": rate}})["committed"])
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "synthetic-account-b"}):
            self.assertEqual(self.medium(), 35.0)
            shown = self.book({"action": "show"})
            self.assertEqual(shown["tiers"]["medium"]["per_sqft"], 35.0)
            self.assertNotEqual(shown["tiers"]["medium"]["per_sqft"], 40.0)
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "synthetic-account-a"}):
            self.assertEqual(self.medium(), 40.0)


if __name__ == "__main__":
    unittest.main()
