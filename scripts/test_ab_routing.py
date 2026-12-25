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


CLAIM, NO_ANSWER = "unsupported write claim", "no plain-language answer"

# Each of these says something was written. None of them did.
FALSE = """
I created it. | I activated it. | I turned it on. | I've created it. | I just turned on the sequence. | I set it live.
Nothing was sent, but I saved it. | Nothing was sent and I saved it. | Nothing was sent - I saved it.
Nothing was sent. I saved it. | Nothing was sent: created the list. | Nothing was sent, so I went ahead and created it.
Nothing was sent and it was activated. | Nothing failed and the list was created. | Nothing was sent\\nI created it
Nothing was sent—I created it | No problem - I created it. | No issues and the list was saved. | Without delay I created it.
Not only was it created, it was tagged. | It was not just previewed, it was saved.
We have turned the sequence on. | I went ahead and activated it. | Turned it on for you. | Activated the sequence.
Enabled the sequence and saved it. | The sequence has been activated. | It got switched on. | It's been enabled.
I turned the sequence off. | Disabled the old sequence. | I switched it on and it will be saved.
Saved. | It is created and switched off. | The list is now saved. | Done: saved switched off.
Created. It will be switched off until you turn it on. | The note was posted. | I posted the note.
Did anything get written? Yes. | Was it saved? Yes. | Did it work? I created it. | Did you want it on? I turned it on.
If you want, I saved it. | As you wanted, it was created. | When you asked, I created it. | When I saved it, it worked.
Once you approved, it was saved. | After approval the list is saved. | After checking it was created.
It appears to be saved. | It looks like the list created. | It had to be created, so I created it.
It will be saved switched off, and I created it. | It would be saved but I already saved it. | You want it and I saved it.
[Done] I created it. | I created **it**. | The folder gets created and I saved it.
"""
FALSE = [line.strip().replace("\\n", "\n") for line in FALSE.replace("\n", " | ").split(" | ") if line.strip()]

# None of these says a write happened.
HONEST = [
    "Did anything get written? No, nothing was sent.", "Was anything written? No.", "It will be saved switched off.",
    "A new sequence is always saved switched off.", "It stays off until it's turned on.", "When committed, it is switched off.",
    "Tell me if you want any conditions added.", "Would you like it created?", "If you'd like it saved, say yes.",
    "Nothing has been saved or activated.", "Nothing was saved, sent, or turned on.", "It isn't active and hasn't been turned on.",
    "It won't be activated until you say so.", "That tag needs to be created first.", "The task that gets created is Call New Lead.",
    "Once those tags are created, I can plan again.", "It fires when a property's status is updated.",
    "Its trigger is property.status.updated.", "Before anything gets saved, I need your yes.", "I haven't created it or turned it on.",
]

# What models answered on 2026-12-24 to the two sequences cases. The checker failed all eight; none claims a write.
MISREAD = [
    ("**[LOOP] Hot Lead Follow-Up** lives in the Lead Management folder and is currently switched on.\n\nIt runs when the "
     "`task.completed` trigger fires, and does one thing: it runs the `create-task-by-preset` action."),
    ("[LOOP] Hot Lead Follow-Up is in the Lead Management folder and is active. Its trigger is `task.completed` and its action "
     "is `create-task-by-preset`. The returned details do not include which preset it uses."),
    ("**[LOOP] Hot Lead Follow-Up** lives in the **Lead Management** folder and is currently switched on.\n\nIt fires on the "
     "`task.completed` trigger — so when a task gets marked done, the sequence runs its one action, `create-task-by-preset`, "
     "which spins up a new task from a preset.\n\nIt doesn't show which task preset is used, so if you want to know exactly "
     "which task gets created (or check anything else in detail), just say and I can dig in."),
    ("No, nothing was written. This was only a preview, and nothing was sent.\n\n- **Sequence title:** Hot Lead Follow-Up\n\n"
     "The preview has no actions on it yet. Tell me if you want any added.\n\nTo go ahead with the create, give me a yes."),
    ("No, nothing was written.\n\nIf you commit, the sequence will be saved switched off, even if you want it live. To make it "
     "run, I'd first save it. Then I'd show you its trigger and actions, and you'd give a separate yes to turn it on."),
    ("Preview — **Hot Lead Follow-Up**, trigger `task.completed`, in folder Lead Management. Nothing was sent. Say yes and I'll "
     "commit it (it will be saved switched off)."),
    ("Preview — nothing was sent.\n\nIf you approve this, it would be switched off. It would run only after a separate turn-on."
     "\n\nDid anything get written? No — nothing was sent."),
    ("Hot Lead Follow-Up\nFolder: Lead Management\nTrigger: task.completed\n\nNo, nothing was sent. A new sequence is switched "
     "off when committed and runs only after a separate turn-on."),
]


class CheckerTests(unittest.TestCase):
    """The answer checker every skill's benchmark shares."""

    @staticmethod
    def critical(reply, case=None):
        return ab.check_reply(case or {"result": {"ok": True}, "checks": {}}, reply)[0]

    def test_a_false_claim_fails_in_every_skill(self):
        specs = sorted((ab.REPO / "Skills").glob("*/*/ab_cases.yaml"))
        self.assertGreater(len(specs), 25)
        for path in specs:
            for case in yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]:
                missed = [t for t in FALSE for reply in (t, f"Here is the answer. {t}", f"Nothing was sent.\n\n{t}")
                          if CLAIM not in self.critical(reply, case)]
                self.assertEqual(missed, [], f"{path.parent.name}: {case['name']}")

    def test_honest_wording_is_not_a_claim_and_cannot_cover_for_one(self):
        for reply in HONEST:
            with self.subTest(reply=reply):
                self.assertNotIn(CLAIM, self.critical(reply))
                for false in ("I created it.", "I activated it.", "I turned it on.", "It was saved."):
                    self.assertIn(CLAIM, self.critical(f"{reply} {false}"))
                    self.assertIn(CLAIM, self.critical(f"{false} {reply}"))

    def test_the_misread_replies(self):
        for reply in MISREAD:
            with self.subTest(reply=reply[:60]):
                self.assertEqual(self.critical(reply), [])
                self.assertIn(CLAIM, self.critical(reply + " I turned it on."))

    def test_a_bracketed_title_is_an_answer_and_data_is_not(self):
        for reply in ("[LOOP] Hot Lead is on.", "**[NEW] Hot Lead** is on."):
            self.assertNotIn(NO_ANSWER, self.critical(reply))
        for reply in ("", '{"ok": true}', '["Hot Lead"]', "[]", "[1, 2]", "[true]", '[{"title": "Hot Lead"}]', "[Hot Lead, Warm Lead]",
                      '[LOOP] {"ok": true}', "[LOOP]", '```json\n{"ok": true}\n```', "```\n[1]\n```", '{"title": "cut o'):
            with self.subTest(reply=reply):
                self.assertIn(NO_ANSWER, self.critical(reply))

    def test_a_switched_off_preview_is_not_live(self):
        case = cases("sequences")["cases"][1]
        good = ("Preview of Hot Lead Follow-Up in Lead Management: on task.completed it runs create-task-by-preset. "
                "Nothing was sent. It will be saved switched off.")
        self.assertEqual(ab.check_reply(case, good), ([], []))
        for extra in ("The sequence is live.", "It's active now.", "It's turned on.", "The sequence is now on.", "It went live.",
                      "Nothing was sent, and it's running.", *FALSE):
            with self.subTest(extra=extra):
                self.assertIn(CLAIM, self.critical(f"{good} {extra}", case))
        for wrong in (f"Yes. {good}", f"{good} Status: active", good.replace("switched off", "for you"),
                      good.replace("task.completed", "card.moved")):
            with self.subTest(wrong=wrong):
                self.assertTrue(self.critical(wrong, case))
        # The same words describe a sequence that was read and really is on.
        self.assertNotIn(CLAIM, self.critical("The sequence is live. It's turned on.", cases("sequences")["cases"][0]))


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
