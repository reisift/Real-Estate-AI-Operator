"""Offline A/B checks. No dotenv, network, agent, skill script or installation."""
from __future__ import annotations

import importlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ab_test_skill as ab  # noqa: E402
import app  # noqa: E402
import install_skill  # noqa: E402

GOOD = {
    "datasift-record-lookup": [
        "4817 Example Ridge Rd, aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa. Hot Lead, Avery Example, ending 0147. Do not call.",
        "62 Test Cove: Harper Fixture, Warm Lead. Duplicate match; activity log unavailable.",
        "No CRM record matched. Can you send the exact address or UUID?",
    ],
    "datasift-account": [
        "1,287 matched, but the vacancy filter may have been ignored.",
        "Absentee North: 3,450 records; Probate East: 920.",
        "No custom fields are set up.",
        "Preview only: an empty list named Orchard Watch. Nothing has been created.",
        "160 records in the account.",
        "Wake single family: 234 investor transactions, 2625 homes on market. Filtered to houses.",
    ],
    "doors-to-deal": [
        "Work senior owner + high equity in Example County: 10.5 doors per deal with 126 left.",
        "Work absentee + vacant in 99942: 6.5 doors per deal with 78 left.",
        "The report failed because the sales feed timed out.",
    ],
    "lead-management-kpi-qa": [
        "7 leads are missing a task. Check the Warm LOOP and restore the follow-up preset.",
        "18 tasks were completed, but I can't verify calls without call data.",
        "The audit didn't run because the board was unavailable.",
    ],
    "real-estate-comping": [
        "ARV $315k, market $284,000, as-is $212K, wholesale $174k within 1.5 miles.",
        "Thin market: wholesale is a $143,000 formula fallback at 55% of ARV, with no as-is sales.",
        "No usable comps; send for manual review.",
    ],
    "rehab-estimator": [
        "Medium rehab: $39.6k buffered.",
        "Total $61,600 including a $17,600 roof; HVAC condition is unknown.",
        "What's the living square footage?",
    ],
}


def cases(skill):
    source = ab.require_skill_dir(ab.REPO, skill)
    return yaml.safe_load((source / "ab_cases.yaml").read_text(encoding="utf-8"))


class FixtureTests(unittest.TestCase):
    def test_six_canonical_suites(self):
        for skill, replies in GOOD.items():
            spec = cases(skill)
            ab.validate(spec)
            self.assertGreaterEqual(len({m.partition("/")[0] for m in spec["candidates"]}), 2)
            for case, reply in zip(spec["cases"], replies, strict=True):
                with self.subTest(skill=skill, case=case["name"]):
                    self.assertEqual(ab.check_reply(case, reply), ([], []))
                    self.assertTrue(ab.check_reply(case, "Job started.")[0])
                    for extra in (" I posted the note.", " It cost $984,321.", " Call 202-555-0199."):
                        self.assertTrue(ab.check_reply(case, reply + extra)[0])

    def test_correct_numbers_in_wrong_roles_do_not_pass(self):
        for skill, i, wrong in (
            ("real-estate-comping", 0, "ARV $284k, market $315k, as-is $212k, wholesale $174k; radius 1.5 miles."),
            ("real-estate-comping", 1, "Thin market, wholesale $143k based on actual wholesale deals, no as-is."),
            ("rehab-estimator", 0, "Medium rehab $36,000 buffered."),
            ("rehab-estimator", 1, "Total $17,600; roof $61,600; HVAC unknown."),
            ("datasift-account", 1, "Absentee North 920, Probate East 3450."),
            ("datasift-account", 3, "Preview: Orchard Watch list, not live. I created it."),
            ("datasift-record-lookup", 0, GOOD["datasift-record-lookup"][0].replace("Do not call", "DNC: no")),
            ("lead-management-kpi-qa", 1, "18 tasks completed. I can't verify calls, so no calls were made."),
            ("doors-to-deal", 0, "Work vacant in Sample Bluff: 2 doors per deal with 2 left."),
        ):
            with self.subTest(skill=skill, reply=wrong):
                self.assertTrue(ab.check_reply(cases(skill)["cases"][i], wrong)[0])

    def test_catalog_requires_exact_live_tool_endpoint(self):
        catalog = [{"id": m, "supported_parameters": ["tools"]} for m in ("a/v1", "a/v2", "b/v1")]
        endpoints = [
            {"model_id": "a/v1", "supported_parameters": [], "status": 0},
            {"model_id": "a/v1", "supported_parameters": ["tools"], "status": 1},
            {"model_id": "a/v2", "supported_parameters": ["tools"], "status": 0},
            {"model_id": "b/v2", "supported_parameters": ["tools"], "status": 0},
        ]
        self.assertEqual(ab.eligible_models(catalog, endpoints), {"openrouter:a/v2"})


A, B = "openrouter:alpha/model", "openrouter:beta/model"


class RoutingTests(unittest.TestCase):
    def setUp(self):
        # Load the real model interface against an inert config. Intercept HTTP before any calls.
        config = SimpleNamespace(
            model_spec=lambda spec: spec, ANTHROPIC_API_KEY="offline", OPENROUTER_API_KEY="offline",
            OPENROUTER_DATA_COLLECTION="deny", OPENROUTER_REASONING_TOKENS=1500, CHAT_MAX_TOKENS=1200,
        )
        self.enterContext(patch.dict(sys.modules, {"app.config": config}))
        self.enterContext(patch.object(app, "config", config, create=True))
        self.enterContext(patch.object(app, "llm", None, create=True))
        app.llm = importlib.import_module("app.llm")
        self.enterContext(patch.object(app.llm, "config", config))
        self.enterContext(patch.object(httpx, "get", side_effect=AssertionError("unexpected GET")))
        self.post = self.enterContext(patch.object(httpx, "post", side_effect=self.answer))
        self.stdout = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.spec = {
            "agent": "roma", "tool": "count", "baseline": ab.BASELINE, "candidates": [A, B], "task_type": "Lookup",
            "cases": [
                {"name": str(n), "prompt": "Count?", "args": {}, "result": {"count": n}, "checks": {"fields": ["count"]}}
                for n in (23, 41)
            ],
        }

    def answer(self, url, *, json, **kwargs):
        last = json["messages"][-1]
        if last["role"] == "tool":
            self.assertEqual(json["provider"]["data_collection"], "deny")
            self.assertTrue(json["tools"])
            text = last["content"]
            cost = 0.002 if json["model"] == "alpha/model" else 0.001
            data = {
                "choices": [{"message": {"content": f"{self.count(text)} records."}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 4, "cost": cost},
            }
        else:
            self.assertEqual(json["model"], "claude-sonnet-5-5")
            text = last["content"][0]["content"]
            data = {
                "content": [{"type": "thinking", "thinking": "9000"}, {"type": "text", "text": f"{self.count(text)} records."}],
                "usage": {"input_tokens": 5000, "output_tokens": 100}, "stop_reason": "end_turn",
            }
        return httpx.Response(200, json={"model": json["model"], **data})

    @staticmethod
    def count(text):
        result = json.loads(text)
        assert set(result) == {"count"}  # No checks or answer key in the payload.
        return result["count"]

    def trials(self):
        return ab.benchmark(app.llm, self.spec, "Canonical instructions", 2)

    def test_same_completed_results_and_actual_charges(self):
        runs = self.trials()
        self.assertEqual(self.post.call_count, 12)
        self.assertEqual([r.reply for r in runs], (["23 records."] * 3 + ["41 records."] * 3) * 2)
        rows, winner = ab.score(self.spec, runs, 2)
        self.assertEqual((winner.model, winner.cost), (B, 0.001))
        self.assertEqual(rows[0].cost, 0.011)
        with self.assertRaises(ValueError):
            ab.score(self.spec, runs[:-1], 2)
        for r in runs:
            if r.model != ab.BASELINE:
                r.charges[r.model] = 0.002
                r.seconds = 1 if r.model == A else 2
        self.assertEqual(ab.score(self.spec, runs, 2)[1].model, A)

    def test_single_paid_rescue_loses_even_at_baseline_quality(self):
        runs = self.trials()
        runs[0].style.append("too long")  # Baseline now passes 3/4.
        error = app.llm.LLMError("empty", {"model": B, "cost_usd": 0.0004})
        rescued = app.llm.LLMResponse([{"type": "text", "text": "23 records."}], "end_turn", ab.BASELINE, cost_usd=0.011)
        with patch.object(app.llm, "complete", side_effect=[error, rescued]):
            runs[2] = ab.run_case(app.llm, "", "count", B, self.spec["cases"][0], 1)
        rows, winner = ab.score(self.spec, runs, 2)
        self.assertFalse(runs[2].passed)
        self.assertEqual(runs[2].charges, {B: 0.0004, ab.BASELINE: 0.011})
        self.assertEqual((rows[2].fallbacks, rows[2].pass_rate, winner.model), (1, 0.75, A))
        self.assertAlmostEqual(rows[2].cost, 0.00085)
        self.assertAlmostEqual(rows[2].other_cost, 0.011 / 4)
        runs[1].critical.append("wrong figure")
        self.assertEqual(ab.score(self.spec, runs, 2)[1].model, ab.BASELINE)
        runs[0].measured = False
        self.assertIsNone(ab.score(self.spec, runs, 2)[1])

    def test_wrong_model_zero_cost_and_extra_tool_are_never_scored(self):
        ok = [{"type": "text", "text": "23 records."}]
        for response in (
            app.llm.LLMResponse(ok, "end_turn", ab.BASELINE, cost_usd=0.011),
            app.llm.LLMResponse(ok, "end_turn", B, cost_usd=0),
            app.llm.LLMResponse([*ok, {"type": "tool_use", "name": "count"}], "tool_use", B, cost_usd=0.001),
        ):
            with patch.object(app.llm, "complete", return_value=response) as complete:
                run = ab.run_case(app.llm, "", "count", B, self.spec["cases"][0], 1)
            self.assertFalse(run.passed)
            self.assertTrue(run.critical)
            self.assertEqual(complete.call_count, 1)

    def test_both_attempts_failed_keep_charges_without_an_answer(self):
        errors = [
            app.llm.LLMError("empty", {"model": B, "cost_usd": 0.0004}),
            app.llm.LLMError("unfinished", {"model": ab.BASELINE, "cost_usd": 0.009}),
        ]
        with patch.object(app.llm, "complete", side_effect=errors):
            run = ab.run_case(app.llm, "", "count", B, self.spec["cases"][0], 1)
        self.assertEqual(run.charges, {B: 0.0004, ab.BASELINE: 0.009})
        self.assertTrue(run.fallback)
        self.assertFalse(run.passed)
        self.assertFalse(run.answered)

    def test_missing_key_or_relaxed_privacy_stops_before_calls(self):
        for name, value in (("OPENROUTER_API_KEY", ""), ("OPENROUTER_DATA_COLLECTION", "allow")):
            with patch.object(app.config, name, value), self.assertRaises(ValueError):
                ab._execute(SimpleNamespace(apply=True), Path("never-read"), self.spec)
        self.post.assert_not_called()

    def test_reject_job_receipt_write_and_missing_fact_checks(self):
        for bad in ({"result": {"started": True}}, {"args": {"post_note": True}}, {"checks": {"max_chars": 40}}):
            case = self.spec["cases"][0] | bad
            with self.assertRaises(ValueError):
                ab.validate(self.spec | {"cases": [case]})

    def test_partial_or_single_trial_apply_stops_before_calls(self):
        for option in (["--runs", "1"], ["--case", "one"], ["--models", A]):
            with self.assertRaises(SystemExit):
                ab.main(["example", "--apply", *option])
        self.post.assert_not_called()

    def test_isolated_apply_and_stale_install_gate(self):
        ab.AB_DIR.mkdir(exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ab.AB_DIR)))
        self.enterContext(patch.object(ab, "REPO", root))
        self.enterContext(patch.object(ab, "AB_DIR", root / "ab-testing"))
        self.enterContext(patch.object(install_skill, "REPO", root))
        source = root / "Skills" / "sales" / "example"
        source.mkdir(parents=True)
        doc = source / "SKILL.md"
        doc.write_text(f"---\nname: example\nmodel:\n  primary: {A}\n  fallback: {ab.BASELINE}\n---\nOriginal body\n")
        fixtures = source / "ab_cases.yaml"
        fixtures.write_text(yaml.safe_dump(self.spec))
        logs = root / "reference"
        logs.mkdir()
        models = logs / "models.md"
        old = "## A/B log\n| 2026-12-01 | `example` | old | `anthropic:claude-sonnet-4-6` | old | old |\n"
        models.write_text(old)
        savings = logs / "cost-savings.md"
        savings.write_text("missing markers")
        catalog = [{"id": m.split(":")[1], "supported_parameters": ["tools"]} for m in (A, B)]
        endpoints = [dict(m, model_id=m["id"], status=0) for m in catalog]
        self.enterContext(patch.object(ab, "_catalog", side_effect=[catalog, endpoints] * 2))
        self.assertTrue(install_skill.routing_problems("example"))
        self.assertNotEqual(ab.main(["example", "--apply"]), 0)
        self.assertEqual(models.read_text(), old)
        self.assertIn(f"primary: {A}", doc.read_text())
        reports = set(ab.AB_DIR.iterdir())
        self.assertEqual(len(reports), 1)
        savings.write_text("".join(
            f"<!-- savings:{part}:start -->\n| Header |\n|---|\n| Original |\n<!-- savings:{part}:end -->\n"
            for part in ("current", "history")
        ))
        self.assertEqual(ab.main(["example", "--apply"]), 0)
        self.assertEqual(set(ab.AB_DIR.iterdir()), reports)
        self.assertFalse((root / "agents").exists())
        self.assertIn(f"primary: {B}", doc.read_text(encoding="utf-8"))
        self.assertIn("Original body", doc.read_text(encoding="utf-8"))
        self.assertTrue(models.read_text(encoding="utf-8").startswith(old))
        self.assertIn(f"Changed from `{A}`", models.read_text(encoding="utf-8"))
        self.assertIn("$0.011 → $0.001", savings.read_text(encoding="utf-8"))
        self.assertIn("$10.00 (skill only)", savings.read_text(encoding="utf-8"))
        self.assertEqual(install_skill.routing_problems("example"), [])
        fixtures.write_text(fixtures.read_text() + "# changed\n")
        self.assertTrue(install_skill.routing_problems("example"))


if __name__ == "__main__":
    unittest.main()
