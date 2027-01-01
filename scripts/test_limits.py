"""Offline: an agent's paid limits and read-only settings hold wherever the work starts.

A direct tool call, a playbook step, a shared pull inside another skill and a schedule all run on
the real registry, runner, scheduler and DataSift client. Only the HTTP layer and the market reads
are synthetic. Every check counts attempted paid opens or writes, not the reply's words.
Run: python scripts/test_limits.py
"""
from __future__ import annotations

import ast
import asyncio
import dataclasses
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import buyer_list  # noqa: E402
import datasift_account as client  # noqa: E402
import market_packet  # noqa: E402
import skill_gate  # noqa: E402
from test_usage_policy import FakeMap, synthetic_market  # noqa: E402

from app import bus, config, fingerprint, registry, runner, scheduler, skills, state, usage  # noqa: E402
from app.registry import load_agents  # noqa: E402
import starter_team  # noqa: E402

COUNTY = {"county": "Citrus", "state": "FL", "property_type": "single family"}
CHAT = {"operator_id": "op", "text": "Pull it, spend the usage."}


def setUpModule():
    starter_team.use()


class Offline(unittest.TestCase):
    """No network, no saved state, no inherited keys. `self.fake.paid` is every paid open attempted."""

    def setUp(self):
        self.agents = load_agents()
        self.fake = FakeMap()
        fake = self.fake
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bus._mem_tasks.clear()
        bus._mem_events.clear()
        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL="", ANTHROPIC_API_KEY=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch("dotenv.load_dotenv", return_value=False),
                  patch.object(market_packet, "CACHE", self.cache / "packets"),
                  patch.object(buyer_list, "CACHE", self.cache / "buyers"),
                  patch.object(client.Account, "_call", lambda acct, m, p, **kw: fake.call(acct, m, p, **kw)),
                  patch.object(client.Account, "usage_left", lambda acct: {"allowance_left": 5000}),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))):
            self.enterContext(p)
        synthetic_market(lambda obj, name, value: self.enterContext(patch.object(obj, name, value)))

    def with_settings(self, name, settings, **changes):
        return dataclasses.replace(self.agents[name], assignments=settings, **changes)

    def call(self, agent, tool_name, payload=CHAT, **args):
        tool = next(t for t in skills.tools_for(agent) if t.name == tool_name)
        with usage.scope(payload):
            out, is_error = skills.run_tool(tool, args)
        return out, is_error


class InvalidAssignments(Offline):
    """F07: settings that can't be read switch skills off; they never fall back to full access."""

    def load(self, text):
        folder = self.cache / "newbie"
        folder.mkdir(exist_ok=True)
        (folder / "agent.yaml").write_text("name: newbie\ndetail_opens_per_pull: 40\n" + text, encoding="utf-8")
        return registry._load_one(folder)

    def test_a_list_or_text_at_the_top_switches_every_skill_off(self):
        for bad in ("assignments:\n  - datasift-account\n  - unique-buyers\n", "assignments: all\n",
                    "assignments: 7\n", "assignments: true\n", "assignments: []\n", "assignments: ''\n",
                    "assignments: false\n"):
            with self.subTest(yaml=bad):
                loaded = self.load(bad)
                agent = dataclasses.replace(loaded, skills_path=self.agents["atlas"].skills_dir)
                self.assertFalse(agent.assigned("unique-buyers"))
                self.assertFalse(agent.may_write("unique-buyers"))
                self.assertEqual(agent.opens_for("unique-buyers"), 0)
                self.assertEqual(skills.tools_for(agent), [])
                self.assertEqual(skills.tools_for(dataclasses.replace(agent, name="copy")), [])

    def test_omitted_and_empty_settings_keep_the_defaults(self):
        for fine in ("", "assignments:\n", "assignments: {}\n"):
            with self.subTest(yaml=fine):
                agent = dataclasses.replace(self.load(fine), skills_path=self.agents["atlas"].skills_dir)
                self.assertTrue(agent.assigned("unique-buyers"))
                self.assertEqual(agent.opens_for("unique-buyers"), 40)

    def test_one_bad_entry_switches_only_that_skill_off(self):
        cases = ("yes", "{enabled: 'no'}", "{paid_opens_per_pull: -1}", "{paid_opens_per_pull: true}",
                 "{paid_opens_per_pull: '5'}", "{writes: 0}", "{can_spend: true}", "[1]", "")
        for entry in cases:
            with self.subTest(entry=entry):
                agent = dataclasses.replace(self.load(f"assignments:\n  unique-buyers: {entry}\n"),
                                            skills_path=self.agents["atlas"].skills_dir)
                self.assertFalse(agent.assigned("unique-buyers"))
                self.assertEqual(agent.opens_for("unique-buyers"), 0)
                self.assertTrue(agent.assigned("market-weather"))

    def test_zero_disabled_and_read_only_hold_at_runtime(self):
        agent = dataclasses.replace(self.load(
            "assignments:\n  unique-buyers: {paid_opens_per_pull: 0}\n  farm-rank: {enabled: false}\n"
            "  datasift-account: {writes: false}\n"), skills_path=self.agents["atlas"].skills_dir)
        names = {t.name for t in skills.tools_for(agent)}
        self.assertNotIn("farm_rank", names)
        self.call(agent, "unique_buyers", **COUNTY)
        self.assertEqual(self.fake.paid, [])
        out, _ = self.call(agent, "datasift_account", action="create-tag", args={"title": "x"}, commit=True)
        self.assertIn("can't make changes", out)

    def test_a_boolean_agent_ceiling_opens_nothing(self):
        for value in ("true", "yes", "'many'", "-5"):
            folder = self.cache / "newbie"
            folder.mkdir(exist_ok=True)
            (folder / "agent.yaml").write_text(f"name: newbie\ndetail_opens_per_pull: {value}\n", encoding="utf-8")
            self.assertEqual(registry._load_one(folder).detail_opens_per_pull, 0, value)


class SharedBoundary(Offline):
    """The assignment's limit wraps every tool, whatever its adapter passes along."""

    def test_an_adapter_that_forgets_its_limit_is_still_held_to_it(self):
        def careless(agent):
            def run(args):
                opened = 0
                for n in range(1, 21):
                    try:
                        client.Account().map_detail(n, commit=True)
                        opened += 1
                    except client.CRMError:
                        break
                return {"ok": True, "opened": opened}
            return skills.Tool(name="unique_buyers", skill="unique-buyers", schema={"name": "unique_buyers"}, run=run)

        for limit, expected in ((0, 0), (4, 4), (None, 20)):
            self.fake.paid.clear()
            settings = {} if limit is None else {"unique-buyers": {"paid_opens_per_pull": limit}}
            with self.subTest(limit=limit), patch.dict(skills._ADAPTERS, {"unique-buyers": careless}):
                self.call(self.with_settings("atlas", settings), "unique_buyers")
                self.assertEqual(len(self.fake.paid), expected)

    def test_the_smallest_of_task_agent_and_assignment_wins(self):
        agent = self.with_settings("atlas", {"unique-buyers": {"paid_opens_per_pull": 6}})
        for cap, expected in ((2, 2), (50, 6)):
            self.fake.paid.clear()
            for f in (self.cache / "packets").glob("*.json"):
                f.unlink()
            with self.subTest(task=cap), client.Account.detail_budget(cap):
                self.call(agent, "unique_buyers", **COUNTY)
            self.assertEqual(len(self.fake.paid), expected)

    def test_free_reopens_are_counted_apart_from_paid_ones(self):
        self.fake.paid.clear()
        with client.Account.detail_budget(1) as allowance:
            account = client.Account()
            account.mark_fetched([{"id": 1, "fetched_this_period": True}, {"id": 2, "fetched_this_period": True}])
            account.map_detail([1, 2, 3], commit=True)
            with self.assertRaises(client.CRMError):
                account.map_detail(4, commit=True)
        self.assertEqual(allowance.used, 1)


class BuyerFinder(Offline):
    """F03: the buyer finder is held to Roma's limit, and never goes past the tool's own 250."""

    AREA = {"zip": "33604", "county": "Hillsborough", "state": "FL"}

    def setUp(self):
        super().setUp()
        rows = [{"id": n, "address": f"{n} Pine St"} for n in range(1, 401)]
        self.enterContext(patch.object(buyer_list, "search", lambda *a, **k: (len(rows), [dict(r) for r in rows])))
        self.enterContext(patch.object(buyer_list, "TOTAL_CAP", 400))

    def opens(self, settings, ceiling=1000, **args):
        self.fake.paid.clear()
        agent = self.with_settings("roma", settings, detail_opens_per_pull=ceiling)
        out, is_error = self.call(agent, "siftmap_buyer_finder", refresh=True, **self.AREA, **args)
        self.assertFalse(is_error, out[:400])
        return len(self.fake.paid), json.loads(out)

    def test_zero_a_smaller_limit_and_the_tool_maximum(self):
        paid, out = self.opens({"siftmap-buyer-finder": {"paid_opens_per_pull": 0}})
        self.assertEqual((paid, out["paid_opens"], out["paid_cap"]), (0, 0, 0))
        paid, out = self.opens({"siftmap-buyer-finder": {"paid_opens_per_pull": 7}})
        self.assertEqual((paid, out["paid_cap"]), (7, 7))
        self.assertEqual(self.opens({}, ceiling=12)[0], 12)
        self.assertEqual(self.opens({})[0], buyer_list.PAID_CAP)

    def test_the_refusal_still_wins_over_a_large_limit(self):
        agent = self.with_settings("roma", {})
        self.call(agent, "siftmap_buyer_finder", {"operator_id": "op", "text": "Find buyers but don't spend credits"},
                  **self.AREA)
        self.assertEqual(self.fake.paid, [])


class ChildSteps(Offline):
    """F04: a child's own limit holds inside its parent, and in skills that share its pull."""

    ZERO = {"unique-buyers": {"paid_opens_per_pull": 0}}

    def analyze(self, agent):
        # The operator approved spending; the child's own limit still decides.
        tool = next(t for t in skills.tools_for(agent) if t.name == "market_analysis")
        with usage.scope(CHAT):
            return tool.run({**COUNTY, "spend_usage": True})

    def test_zero_on_the_child_means_zero_directly_and_through_the_parent(self):
        agent = self.with_settings("atlas", self.ZERO)
        out, _ = self.call(agent, "unique_buyers", spend_usage=True, **COUNTY)
        self.assertIn('"unique_buyers_missing": true', out)
        result = self.analyze(agent)
        self.assertEqual(self.fake.paid, [])
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["county_unique_buyers"], "missing buyers were reported as a count")

    def test_a_smaller_child_limit_is_the_total_for_the_whole_analysis(self):
        self.analyze(self.with_settings("atlas", {"unique-buyers": {"paid_opens_per_pull": 3}}))
        self.assertEqual(len(self.fake.paid), 3)

    def test_the_parent_limit_still_applies_and_the_default_still_opens(self):
        self.analyze(self.with_settings("atlas", {"market-analysis": {"paid_opens_per_pull": 2}}))
        self.assertEqual(len(self.fake.paid), 2)
        self.fake.paid.clear()
        for f in (self.cache / "packets").glob("*.json"):
            f.unlink()
        self.analyze(self.with_settings("atlas", {}))
        self.assertEqual(len(self.fake.paid), 10)

    def test_skills_that_share_the_pull_are_held_to_the_same_limit(self):
        agent = self.with_settings("atlas", self.ZERO)
        for name in ("demand_score", "farm_rank"):
            with self.subTest(tool=name):
                out, _ = self.call(agent, name, spend_usage=True, **COUNTY)
                self.assertEqual(self.fake.paid, [])
                self.assertIn('"unique_buyers_missing": true', out)

    def test_a_switched_off_child_is_not_answered_from_its_cache(self):
        self.call(self.with_settings("atlas", {}), "unique_buyers", **COUNTY)
        self.assertEqual(len(self.fake.paid), 10)
        off = self.with_settings("atlas", {"unique-buyers": {"enabled": False}})
        result = self.analyze(off)
        self.assertIn("unique_buyers", result["coverage"]["blocked"])
        self.assertIsNone(result["county_unique_buyers"])
        # A zero limit may still read what was already paid for.
        self.assertEqual(self.analyze(self.with_settings("atlas", self.ZERO))["coverage"]["blocked"], [])
        self.assertEqual(len(self.fake.paid), 10)

    def test_a_zero_limit_does_not_leave_an_empty_count_behind(self):
        self.call(self.with_settings("atlas", self.ZERO), "unique_buyers", **COUNTY)
        self.call(self.with_settings("atlas", {}), "demand_score", **COUNTY)
        self.assertEqual(len(self.fake.paid), 10, "the zero-limit run was saved as if it had counted")

    def underwrite(self, settings, **args):
        import deal_packet

        rows = [{"id": n} for n in range(1, 41)]
        packet = {"comps": {"ok": True, "arv": {"anchor": 300000}, "subject": {
            "zip": "33604", "county": "Hillsborough", "state": "FL", "formatted": "1 Pine St, Tampa, FL 33604"}},
            "rehab": {"ok": True, "recommended": 40000}}
        agent = self.with_settings("roma", settings)
        # Priced on today's book, so underwrite reuses it instead of estimating again.
        prices = skills._load_module(agent.skills_dir / "rehab-estimator" / "scripts" / "price_book.py")
        packet["rehab"]["price_revision"] = prices.revision(None)
        with patch.object(deal_packet, "load", return_value=packet), \
                patch.object(buyer_list, "search", lambda *a, **k: (40, [dict(r) for r in rows])), \
                patch.object(deal_packet, "render_pdf", side_effect=lambda path, **k: (path.write_bytes(b"%PDF"), path)[1]), \
                patch.object(deal_packet, "offer", return_value={"arv": 300000, "mao": 150000}), \
                patch.object(deal_packet, "note", return_value="note"):
            tool = next(t for t in skills.tools_for(agent) if t.name == "underwrite")
            with usage.scope(CHAT):
                return tool.run({"address": "1 Pine St, Tampa, FL 33604", "mode": "full", "spend_usage": True})

    def test_underwrite_holds_the_buyer_list_to_the_buyer_finders_limit(self):
        for limit in (0, 5):
            self.fake.paid.clear()
            for f in (self.cache / "buyers").glob("*.json"):
                f.unlink()
            with self.subTest(limit=limit):
                self.underwrite({"siftmap-buyer-finder": {"paid_opens_per_pull": limit}})
                self.assertEqual(len(self.fake.paid), limit)

    def test_underwrite_skips_the_buyer_list_when_the_buyer_finder_is_off(self):
        self.underwrite({"siftmap-buyer-finder": {"enabled": False}})
        self.assertEqual(self.fake.paid, [])

    def test_every_shared_pull_is_declared(self):
        """A skill whose client code reaches another skill's paid pull has to be in SHARED_PULLS."""
        owners = {("market_packet", "unique_buyers"): "unique-buyers", ("buyer_list", "build"): "siftmap-buyer-finder"}
        calls: dict[tuple[str, str], set[tuple[str, str]]] = {}
        for module in ("market_packet", "buyer_list"):
            tree = ast.parse((ROOT / "clients" / f"{module}.py").read_text(encoding="utf-8"))
            names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
            for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
                calls[(module, fn.name)] = {(module, c.func.id) for c in ast.walk(fn)
                                            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in names}
        for folder in sorted((ROOT / "Skills").glob("*/*")):
            used: set[tuple[str, str]] = set()
            for script in folder.glob("scripts/*.py"):
                for node in ast.walk(ast.parse(script.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.ImportFrom) and node.module in ("market_packet", "buyer_list"):
                        used |= {(node.module, a.name) for a in node.names}
            todo, reached = list(used), set()
            while todo:
                key = todo.pop()
                if key not in reached:
                    reached.add(key)
                    todo.extend(calls.get(key, ()))
            pulls = {owners[k] for k in reached if k in owners} - {folder.name}
            self.assertEqual(pulls, set(skill_gate.SHARED_PULLS.get(folder.name, ())), folder.name)

    def test_a_thread_pool_in_a_skill_or_client_carries_the_limits_or_only_reads(self):
        """A plain ThreadPoolExecutor starts threads without the call's limits (contextvars). These two
        only do free reads. A new one submits through contextvars.copy_context().run."""
        only_reads = {"clients/datasift_account.py": 1, "Skills/sales/lead-management-kpi-qa/scripts/kpi_qa.py": 1}
        found = {}
        for path in [*ROOT.glob("clients/*.py"), *ROOT.glob("Skills/*/*/scripts/*.py")]:
            text = path.read_text(encoding="utf-8")
            if "copy_context" not in text and (pools := text.count("ThreadPoolExecutor(")):
                found[path.relative_to(ROOT).as_posix()] = pools
        self.assertEqual(found, only_reads)


class ParentRevision(Offline):
    """F04: changing a child's access or code pauses work its parent queued on the old version."""

    def rev(self, settings, skill="market-analysis", agent="atlas"):
        return fingerprint.revision(self.with_settings(agent, settings), skill)

    def test_a_child_setting_changes_its_parents_and_nothing_else(self):
        before = {s: self.rev({}, s) for s in self.agents["atlas"].installed_skills()}
        for settings in ({"paid_opens_per_pull": 0}, {"writes": False}, {"enabled": False}):
            with self.subTest(settings=settings):
                after = {s: self.rev({"unique-buyers": settings}, s) for s in before}
                self.assertEqual({s for s in before if before[s] != after[s]},
                                 {"unique-buyers", "market-analysis", "demand-score", "farm-rank"})
        self.assertNotEqual(self.rev({}, "underwrite", "roma"),
                            self.rev({"siftmap-buyer-finder": {"paid_opens_per_pull": 1}}, "underwrite", "roma"))
        self.assertEqual(self.rev({}, "lm-hygiene-audit", "roma"),
                         self.rev({"siftmap-buyer-finder": {"paid_opens_per_pull": 1}}, "lm-hygiene-audit", "roma"))

    def test_a_child_adapter_change_changes_the_parent(self):
        before = self.rev({})
        real = fingerprint.adapter
        with patch.object(fingerprint, "adapter", lambda s: "changed" if s == "unique-buyers" else real(s)):
            self.assertNotEqual(self.rev({}), before)
        with patch.object(fingerprint, "adapter", lambda s: "changed" if s == "doors-to-deal" else real(s)):
            self.assertEqual(self.rev({}), before)

    def test_a_job_queued_before_the_child_changed_does_not_run(self):
        from app import jobs

        agent = self.with_settings("atlas", {})
        queued = {"tool": "market_analysis", "skill": "market-analysis", "args": {**COUNTY, "spend_usage": True},
                  "skill_revision": skills.revision(agent, "market-analysis")}
        changed = self.with_settings("atlas", {"unique-buyers": {"paid_opens_per_pull": 0}})
        out = jobs.run_skill_job(changed, queued)
        self.assertTrue(out.get("paused"), out)
        self.assertEqual(self.fake.paid, [])


class ScheduledWork(Offline):
    """F02: a schedule reads and reports. It runs only as agent.yaml says when it runs."""

    WHEN = datetime(2031, 3, 4, 13, 5, tzinfo=timezone.utc)  # 08:05 New York
    PLAN = {"skill": "unique-buyers", "at": "08:00", "channel": "atlas", "inputs": COUNTY}

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(scheduler, "resolve_channel", lambda agent, s: f"room-{s.get('channel') or agent.name}"))
        self.enterContext(patch.object(scheduler.rate_queue, "drain", return_value=[]))
        self.enterContext(patch.object(scheduler.rate_queue, "hourly_update"))
        self.enterContext(patch.object(scheduler, "_now", lambda: self.WHEN))
        self.live = {}
        self.enterContext(patch.object(scheduler, "load_agents", side_effect=lambda: dict(self.live)))
        self.enterContext(patch.object(runner, "load_agents", side_effect=lambda: dict(self.live)))
        self.set_schedules(self.PLAN)

    def set_schedules(self, *plans, **changes):
        self.live["atlas"] = dataclasses.replace(self.agents["atlas"], schedules=[dict(p) for p in plans], **changes)

    def tick(self, when=None):
        scheduler._last_tick = 0.0
        scheduler._warned.clear()
        return scheduler.tick(when or self.WHEN, force=True)

    def run_task(self, task):
        # A worker holds the agent it loaded at start-up; the check has to read the current one.
        worker_copy = dataclasses.replace(self.agents["atlas"], schedules=[dict(self.PLAN)])
        return asyncio.run(runner.run_agent(worker_copy, task["task_type"], dict(task["payload"])))

    def test_a_tool_that_spends_by_default_spends_nothing_on_a_schedule(self):
        (task,) = self.tick()
        result = self.run_task(task)
        self.assertEqual(self.fake.paid, [])
        self.assertIn("nique", result.text)
        self.fake.paid.clear()
        self.call(self.live["atlas"], "unique_buyers", **COUNTY)
        self.assertEqual(len(self.fake.paid), 10, "the same tool still opens when the operator asks")

    def test_a_schedule_cannot_write_to_the_account(self):
        sent = []

        def writer(agent):
            def run(args):
                account = client.Account()
                tries = {
                    "write": lambda: account._write("POST", f"{client.API}/tag/", {"title": "x"}, commit=True),
                    "call": lambda: account._call("POST", f"{client.API}/tag/", body={"title": "x"}),
                    "request": lambda: account.request(f"{client.API}/tag/", method="POST", body={"title": "x"}),
                    "map": lambda: account._map("/filters/", method="POST", body={"name": "x"}),
                }
                blocked = []
                for name, attempt in tries.items():
                    try:
                        attempt()
                    except client.CRMError as exc:
                        if "schedule" in str(exc):
                            blocked.append(name)
                # Reads that travel as POST still work.
                account._call("POST", "/properties/search/", body={}, base="map")
                return {"ok": True, "blocked": blocked}
            return skills.Tool(name="unique_buyers", skill="unique-buyers", schema=self.schema, run=run)

        self.schema = next(t for t in skills.tools_for(self.live["atlas"]) if t.name == "unique_buyers").schema
        (task,) = self.tick()

        def http(request, timeout=0):
            sent.append((request.get_method(), request.full_url))
            return io.BytesIO(b"{}")

        with patch.object(client.Account, "_call", CALL), patch("urllib.request.urlopen", http), \
                patch.object(client, "get_headers", return_value={}), \
                patch.dict(skills._ADAPTERS, {"unique-buyers": writer}), \
                patch.object(skills, "revision", return_value=task["payload"].get("skill_revision", "")), \
                patch.object(skills, "run_tool", side_effect=lambda tool, args, att=None: (json.dumps(tool.run(args)), True)):
            result = self.run_task(task)
        self.assertIn('["write", "call", "request", "map"]', result.text)
        self.assertEqual(len(sent), 1, sent)

    def test_removed_and_paused_schedules_do_not_run(self):
        for change in ((), ({**self.PLAN, "active": False},)):
            with self.subTest(change=change):
                state._mem.clear()
                self.set_schedules(self.PLAN)
                (task,) = self.tick()
                self.set_schedules(*change)
                result = self.run_task(task)
                self.assertEqual(self.fake.paid, [])
                self.assertEqual(result.text, "", "a schedule that was removed posted something")

    def test_an_edited_schedule_runs_as_it_is_now_and_only_once(self):
        ran = []
        real = skills.run_tool
        self.enterContext(patch.object(skills, "run_tool",
                                       side_effect=lambda t, a, att=None: (ran.append(dict(a)), real(t, a, att))[1]))
        (old,) = self.tick()
        self.set_schedules({**self.PLAN, "inputs": {**COUNTY, "zip": "34450"}, "channel": "reports"})
        self.assertEqual(self.run_task(old).text, "")
        self.assertEqual(ran, [])
        (new,) = self.tick()
        self.assertEqual(new["payload"]["channel_id"], "room-reports")
        self.run_task(new)
        self.assertEqual([r.get("zip") for r in ran], ["34450"])
        self.assertEqual(self.tick(), [], "the day's run fired twice")
        # The first task arriving again changes nothing.
        self.assertEqual(self.run_task(old).text, "")
        self.assertEqual(self.tick(), [])
        self.assertEqual(len(ran), 1)

    def test_a_changed_skill_or_setting_reruns_on_the_current_version(self):
        (old,) = self.tick()
        self.set_schedules(self.PLAN, assignments={"unique-buyers": {"paid_opens_per_pull": 2}})
        self.assertEqual(self.run_task(old).text, "")
        (new,) = self.tick()
        self.assertNotEqual(new["payload"]["skill_revision"], old["payload"]["skill_revision"])
        self.assertTrue(self.run_task(new).text)
        self.assertEqual(self.fake.paid, [])

    def test_a_second_change_the_same_day_says_so_instead_of_looping(self):
        (first,) = self.tick()
        self.set_schedules({**self.PLAN, "inputs": {**COUNTY, "zip": "34450"}})
        self.run_task(first)
        (second,) = self.tick()
        self.set_schedules({**self.PLAN, "inputs": {**COUNTY, "zip": "34461"}})
        self.assertIn("didn't run", self.run_task(second).text)
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.fake.paid, [])

    def test_a_switched_off_skill_does_not_run_and_says_so(self):
        (task,) = self.tick()
        self.set_schedules(self.PLAN, assignments={"unique-buyers": {"enabled": False}})
        result = self.run_task(task)
        self.assertIn("isn't active", result.text)
        self.assertEqual(self.fake.paid, [])

    def test_two_times_a_day_each_run_once(self):
        evening = {**self.PLAN, "at": "16:00"}
        self.set_schedules(self.PLAN, evening)
        fired = []
        for hour in (13, 14, 21, 22):
            fired += self.tick(self.WHEN.replace(hour=hour))
        self.assertEqual([t["payload"]["schedule_id"] for t in fired], ["unique-buyers@08:00", "unique-buyers@16:00"])
        self.assertTrue(all(self.run_task(t).text for t in fired))

    def test_run_now_uses_the_schedule_and_the_same_rules(self):
        task = scheduler.run_now("atlas", "unique-buyers")
        self.assertTrue(self.run_task(task).text)
        self.assertEqual(self.fake.paid, [])
        self.assertEqual(len(self.tick()), 1, "a manual run used up the day's scheduled run")

    def test_the_four_shipped_schedules_still_check_out(self):
        shipped = {name: a for name, a in self.agents.items() if a.schedules}
        self.assertEqual(sum(len(a.schedules) for a in shipped.values()), 4)
        for agent in shipped.values():
            self.assertEqual(scheduler.problems(agent), [])
            for schedule in agent.schedules:
                self.live[agent.name] = agent
                task = scheduler.enqueue(agent, schedule, reason="scheduled")
                self.assertEqual(scheduler.superseded(agent, task["payload"]), "")


CALL = client.Account.__dict__["_call"]


if __name__ == "__main__":
    unittest.main()
