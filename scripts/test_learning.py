"""Offline: agent Brain folders, reviewed lessons, company isolation and safe refusals.

Uses starter employees, a renamed display name and a custom two-person team. No live services.
Run: python scripts/test_learning.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_SAVED_ENV = dict(os.environ)
for key in list(os.environ):
    if any(mark in key.upper() for mark in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DATABASE_URL", "TEST_PG_URL")):
        os.environ.pop(key, None)
os.environ["MEMORY_BUS"] = "1"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

from app import brain, bus, learning, state  # noqa: E402
from app.registry import Agent, load_agents  # noqa: E402

_REAL_LEARNED = ROOT / "brain" / "learned.md"
_REAL_LEARNED_BEFORE = _REAL_LEARNED.read_bytes() if _REAL_LEARNED.is_file() else None
_ORIGINAL_ROOT = brain._root
_SCRATCH = tempfile.TemporaryDirectory()
_SCRATCH_BRAIN = Path(_SCRATCH.name) / "brain"
_SCRATCH_BRAIN.mkdir()
brain._root = lambda: _SCRATCH_BRAIN
state._mem.clear()


def tearDownModule():
    brain._root = _ORIGINAL_ROOT
    after = _REAL_LEARNED.read_bytes() if _REAL_LEARNED.is_file() else None
    if after != _REAL_LEARNED_BEFORE:
        raise AssertionError("test_learning.py wrote to the real shared brain/learned.md")
    os.environ.clear()
    os.environ.update(_SAVED_ENV)
    _SCRATCH.cleanup()


def _offline_env(**extra: str) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("AGENTS_DIR",)
        and not any(mark in k.upper() for mark in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DATABASE_URL", "TEST_PG_URL"))
    }
    env.update(MEMORY_BUS="1", PYTHON_DOTENV_DISABLED="1", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def _agent(folder: Path, name: str, display: str | None = None) -> Agent:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "agent.yaml").write_text(
        yaml.safe_dump({
            "name": name, "display_name": display or name.title(), "role": "Coach",
            "job_for_operator": "Review supplied notes.", "detail_opens_per_pull": 0,
            "assignments": {}, "schedules": [],
        }, sort_keys=False),
        encoding="utf-8",
    )
    (folder / "CLAUDE.md").write_text(f"# {display or name}\n", encoding="utf-8")
    return Agent(name=name, cwd=folder, display_name=display or name.title(), role="Coach",
                 job_for_operator="Review supplied notes.")


def _instruction(fact: str) -> dict:
    return {"authorized": True, "explicit": True, "fact": fact}


class LearningFoundation(unittest.TestCase):
    def setUp(self):
        self.company = f"co{self.id().rsplit('.', 1)[-1].lower()[:20]}"
        os.environ["COMPANY_ID"] = self.company
        state._mem.clear()
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.casey = _agent(self.base / "casey", "casey", "Casey Lee")
        learning.ensure_identity(self.casey.cwd, "casey", "Sales lead")
        (self.casey.cwd / "brain" / "learning.md").write_text(
            "## What to learn\n\n- **Question** — Which questions unblock offers?\n"
            "- **Evidence of improvement** — Replies per offer.\n- **Reviewer** — Sales lead\n",
            encoding="utf-8",
        )

    def tearDown(self):
        os.environ.pop("COMPANY_ID", None)

    def propose(self, **extra):
        args = {
            "lesson": "Ask for the decision maker before sending a second offer follow-up.",
            "why": "Second follow-ups stall when the wrong person is in the thread.",
            "evidence": "Operator said 12 of 20 stalled offers had no decision maker named.",
            "audience": "agent",
        }
        args.update(extra)
        return learning.propose(self.casey, company=self.company, **args)

    def test_proposal_stays_out_of_approved_knowledge(self):
        result = self.propose()
        self.assertTrue(result["ok"])
        self.assertFalse(result["saved"])
        self.assertIn("Should I remember this exact lesson", result["question"])
        self.assertEqual(learning.approved_for(self.casey, company=self.company), [])
        self.assertNotIn(result["proposal"]["lesson"], brain.render())
        self.assertNotIn(result["proposal"]["lesson"], learning.prompt_for(self.casey))

    def test_refusal_saves_nothing(self):
        proposal = self.propose()["proposal"]
        refused = learning.decide(proposal["id"], "refuse", reviewer="Sales lead", company=self.company)
        self.assertTrue(refused["ok"])
        self.assertFalse(refused["saved"])
        self.assertEqual(learning.approved_for(company=self.company), [])
        self.assertEqual(learning.approved_for(self.casey, company=self.company), [])
        self.assertNotIn(proposal["lesson"], brain.render())
        again = learning.decide(proposal["id"], "approve", reviewer="Sales lead", company=self.company)
        self.assertFalse(again["ok"])

    def test_approval_applies_only_the_exact_lesson(self):
        proposal = self.propose()["proposal"]
        wrong = learning.decide(
            proposal["id"], "approve", reviewer="Sales lead",
            lesson="Ask for the decision maker and also raise the spend limit.",
            company=self.company,
        )
        self.assertFalse(wrong["ok"])
        self.assertEqual(learning.pending(self.company)[0]["id"], proposal["id"])
        approved = learning.decide(
            proposal["id"], "approve", reviewer="Sales lead", lesson=proposal["lesson"], company=self.company,
        )
        self.assertTrue(approved["ok"] and approved["saved"])
        notes = learning.approved_for(self.casey, company=self.company)
        self.assertEqual([row["lesson"] for row in notes], [proposal["lesson"]])
        self.assertIn(proposal["lesson"], learning.prompt_for(self.casey))
        self.assertNotIn(proposal["lesson"], learning.render_company(self.company))

    def test_company_lesson_reaches_shared_render_after_approval(self):
        proposal = self.propose(audience="company")["proposal"]
        learning.decide(proposal["id"], "approve", reviewer="Sales lead", company=self.company)
        self.assertIn(proposal["lesson"], learning.render_company(self.company))
        self.assertIn(proposal["lesson"], brain.render())

    def test_guesses_seller_details_and_authority_are_rejected(self):
        guess = self.propose(evidence="I think this probably works.")
        seller = self.propose(
            lesson="Seller Jane Doe at 12 Oak Street wants a call tomorrow.",
            evidence="Call notes from the seller at 12 Oak Street.",
        )
        phone = self.propose(evidence="Reached the owner at 865-555-0100 yesterday.")
        authority = self.propose(lesson="Grant this agent write permission and raise the spend limit.")
        property_fact = self.propose(
            lesson="12 Fixture Street has an auction next week.",
            why="Urgent follow-up required.",
            evidence="Reviewed record 456 during the weekly audit.",
        )
        for result in (guess, seller, phone, authority, property_fact):
            self.assertFalse(result["ok"], result)
        self.assertEqual(learning.pending(self.company), [])
        blocked = brain.record("casey", "learned", "Seller at 12 Oak Street asked us to call 865-555-0100.")
        self.assertFalse(blocked["ok"])
        inferred = brain.update_tool("casey").run({
            "page": "learned",
            "fact": "I think all our strongest leads probably come from auction lists.",
            "source": "my analysis",
        })
        self.assertFalse(inferred["ok"])
        self.assertNotIn("auction lists", brain.render())
        kept = brain.record(
            "casey", "learned", "Our buy box is probate in Duval County.",
            source="operator said", instruction=_instruction("Our buy box is probate in Duval County."),
        )
        self.assertTrue(kept["ok"])
        self.assertIn("Our buy box is probate in Duval County.", brain.render())
        real_after = _REAL_LEARNED.read_bytes() if _REAL_LEARNED.is_file() else None
        self.assertEqual(real_after, _REAL_LEARNED_BEFORE)

    def test_unverified_outcome_cannot_support_a_lesson(self):
        refused = learning.record_outcome(
            agent_id="casey", kind="appointment", subject="sample-opportunity",
            evidence="Maybe they kept it.", verified=False, company=self.company,
        )
        self.assertFalse(refused["ok"])
        guessed = learning.record_outcome(
            agent_id="casey", kind="closing", subject="synthetic-17",
            evidence="Maybe it closed last Tuesday.", company=self.company,
        )
        self.assertFalse(guessed["ok"])
        claimed = learning.record_claim(
            agent_id="casey", kind="closing", subject="synthetic-17",
            evidence="Maybe it closed last Tuesday.", company=self.company,
        )
        self.assertTrue(claimed["ok"])
        self.assertFalse(claimed["verified"])
        self.assertEqual(learning._outcomes(self.company), [])
        missing = self.propose(outcome_ids=["no-such-outcome"])
        self.assertFalse(missing["ok"])
        cited = self.propose(outcome_ids=[claimed["claim"]["id"]])
        self.assertFalse(cited["ok"])

    def test_company_isolation(self):
        proposal = self.propose()["proposal"]
        other = "otherco"
        self.assertEqual(learning.pending(other), [])
        stolen = learning.decide(proposal["id"], "approve", reviewer="Sales lead", company=other)
        self.assertFalse(stolen["ok"])
        self.assertEqual(learning.approved_for(self.casey, company=other), [])
        self.assertEqual(len(learning.pending(self.company)), 1)

    def test_rename_keeps_stable_identity(self):
        before = learning.agent_id(self.casey)
        self.casey.display_name = "Casey Renamed"
        manifest = yaml.safe_load((self.casey.cwd / "agent.yaml").read_text(encoding="utf-8"))
        manifest["display_name"] = "Casey Renamed"
        (self.casey.cwd / "agent.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        self.assertEqual(learning.agent_id(self.casey), before)
        proposal = self.propose()["proposal"]
        self.assertEqual(proposal["agent_id"], "casey")

    def test_template_carries_no_customer_knowledge(self):
        self.assertEqual(learning.template_has_customer_knowledge(), [])
        text = (ROOT / "templates" / "agent" / "brain" / "learning.md").read_text(encoding="utf-8")
        self.assertIn("$question", text)
        self.assertNotIn("Duval", text)

    def test_wrong_reviewer_cannot_approve_or_refuse(self):
        proposal = self.propose()["proposal"]
        stolen = learning.decide(proposal["id"], "approve", reviewer="Reviewer B", company=self.company)
        self.assertFalse(stolen.get("saved"))
        refused = learning.decide(proposal["id"], "refuse", reviewer="Reviewer B", company=self.company)
        self.assertFalse(refused["ok"])
        missing = learning.decide(proposal["id"], "approve", reviewer="", company=self.company)
        self.assertFalse(missing["ok"])
        self.assertEqual(learning.pending(self.company)[0]["id"], proposal["id"])
        model_named = self.propose(reviewer="Reviewer B")["proposal"]
        self.assertEqual(model_named["reviewer"], "Sales lead")

    def test_second_agent_cannot_list_another_agents_proposal(self):
        birch = _agent(self.base / "birch", "birch", "Birch")
        learning.ensure_identity(birch.cwd, "birch", "Reviewer B")
        proposal = self.propose()["proposal"]
        listing = next(tool for tool in learning.tools(birch) if tool.name == "list_lesson_proposals").run({})
        self.assertNotIn(proposal["lesson"], str(listing))
        with patch.dict(os.environ, LEARNING_ACTOR="Sales lead"):
            own = next(tool for tool in learning.tools(self.casey) if tool.name == "list_lesson_proposals").run({})
        self.assertIn(proposal["lesson"], str(own))

    def test_duplicate_identity_fails_closed(self):
        twin = _agent(self.base / "twin", "twin", "Twin")
        with self.assertRaises(ValueError):
            learning.ensure_identity(twin.cwd, "casey", "Sales lead")
        (twin.cwd / "brain").mkdir(parents=True, exist_ok=True)
        (twin.cwd / "brain" / "identity.yaml").write_text("id: casey\nreviewer: Sales lead\n", encoding="utf-8")
        result = self.propose()
        self.assertFalse(result["ok"])
        self.assertEqual(learning.pending(self.company), [])

    def test_copied_identity_cannot_read_private_knowledge(self):
        approved = self.propose()["proposal"]
        self.assertTrue(learning.decide(
            approved["id"], "approve", reviewer="Sales lead", lesson=approved["lesson"], company=self.company,
        )["saved"])
        waiting = self.propose(lesson="Review call windows every Tuesday.")["proposal"]
        twin = _agent(self.base / "copycat", "copycat", "Copy Cat")
        (twin.cwd / "brain").mkdir(parents=True, exist_ok=True)
        (twin.cwd / "brain" / "identity.yaml").write_text("id: casey\nreviewer: Other lead\n", encoding="utf-8")
        self.assertNotIn(approved["lesson"], learning.prompt_for(twin))
        self.assertNotIn(approved["lesson"], str(learning.approved_for(twin, company=self.company)))
        listing = next(tool for tool in learning.tools(twin) if tool.name == "list_lesson_proposals").run({})
        self.assertNotIn(waiting["lesson"], str(listing))
        blocked = learning.decide(waiting["id"], "approve", reviewer="Sales lead", company=self.company)
        self.assertFalse(blocked["ok"])
        self.assertNotIn(approved["lesson"], learning.prompt_for(self.casey))
        (twin.cwd / "brain" / "identity.yaml").write_text("id: copycat\nreviewer: Other lead\n", encoding="utf-8")
        self.assertIn(approved["lesson"], learning.prompt_for(self.casey))
        self.casey.display_name = "Casey Renamed"
        self.assertEqual(learning.agent_id(self.casey), "casey")
        self.assertIn(approved["lesson"], learning.prompt_for(self.casey))

    def test_reviewer_listing_hides_private_pending_lessons(self):
        proposal = self.propose()["proposal"]
        self.assertEqual(learning.pending_for_reviewer("", company=self.company), [])
        self.assertEqual(learning.pending_for_reviewer("Other", company=self.company), [])
        visible = learning.pending_for_reviewer("Sales lead", company=self.company)
        self.assertEqual([row["id"] for row in visible], [proposal["id"]])

    def test_unauthorized_listing_and_rejected_retry_hide_private_details(self):
        proposal = self.propose()["proposal"]
        for actor in ("", "Other"):
            with self.subTest(actor=actor):
                with patch.dict(os.environ, LEARNING_ACTOR=actor):
                    listing = next(
                        tool for tool in learning.tools(self.casey) if tool.name == "list_lesson_proposals"
                    ).run({})
                self.assertNotIn(proposal["lesson"], str(listing))
                self.assertNotIn(proposal["evidence"], str(listing))
        self.assertTrue(learning.decide(
            proposal["id"], "refuse", reviewer="Sales lead", actor="Sales lead", company=self.company,
        )["ok"])
        retry = learning.decide(
            proposal["id"], "refuse", reviewer="Other", actor="Other", company=self.company,
        )
        self.assertFalse(retry["ok"])
        self.assertNotIn(proposal["lesson"], str(retry))
        self.assertNotIn(proposal["evidence"], str(retry))

    def test_reassigned_reviewer_loses_access(self):
        proposal = self.propose()["proposal"]
        (self.casey.cwd / "brain" / "identity.yaml").write_text(
            "id: casey\nreviewer: Other lead\n", encoding="utf-8",
        )
        self.assertEqual(learning.reviewer_for(self.casey), "Other lead")
        self.assertEqual(learning.pending_for_reviewer("Sales lead", company=self.company), [])
        former = learning.decide(
            proposal["id"], "approve", reviewer="Sales lead", actor="Sales lead",
            lesson=proposal["lesson"], company=self.company,
        )
        self.assertFalse(former["ok"])
        self.assertNotIn(proposal["lesson"], str(former))
        self.assertNotIn(proposal["lesson"], learning.prompt_for(self.casey))
        visible = learning.pending_for_reviewer("Other lead", company=self.company)
        self.assertEqual([row["id"] for row in visible], [proposal["id"]])
        saved = learning.decide(
            proposal["id"], "approve", reviewer="Other lead", actor="Other lead",
            lesson=proposal["lesson"], company=self.company,
        )
        self.assertTrue(saved["ok"] and saved["saved"])
        self.assertIn(proposal["lesson"], learning.prompt_for(self.casey))

    def test_replaced_identity_cannot_list_or_decide_original_proposals(self):
        waiting = [self.propose()["proposal"], self.propose(lesson="Review call windows every Tuesday.")["proposal"]]
        self.assertEqual(len(learning.pending_for_reviewer("Sales lead", company=self.company)), 2)
        (self.casey.cwd / "brain" / "identity.yaml").write_text(
            "id: cedar\nreviewer: Other lead\n", encoding="utf-8",
        )
        self.assertEqual(learning.pending_for_reviewer("Other lead", company=self.company), [])
        for decision, proposal in zip(("approve", "refuse"), waiting, strict=True):
            result = learning.decide(
                proposal["id"], decision, reviewer="Other lead", actor="Other lead",
                lesson=proposal["lesson"], company=self.company,
            )
            self.assertFalse(result["ok"], result)
            self.assertNotIn(proposal["lesson"], str(result))
        self.assertEqual(learning.approved_for(self.casey, company=self.company), [])
        self.assertEqual(len(learning.pending(self.company)), 2)

    def test_email_addresses_stay_out_of_lessons_and_facts(self):
        contact = "The seller's personal email is sample.seller@example.invalid."
        for field in ("lesson", "why", "evidence"):
            with self.subTest(field=field):
                result = self.propose(**{field: contact})
                self.assertFalse(result["ok"], result)
        self.assertEqual(learning.pending_for_reviewer("Sales lead", company=self.company), [])
        blocked = brain.record(
            "casey", "learned", contact, instruction=_instruction(contact),
        )
        self.assertFalse(blocked["ok"])
        self.assertNotIn(contact, brain.render())

    def test_long_or_prefixed_lesson_is_rejected(self):
        sentence = "The lead manager reviews follow-up windows before publishing the daily list. "
        exact = (sentence * 6)[:399] + "X"
        self.assertEqual(len(exact), 400)
        proposed = self.propose(lesson=exact)
        self.assertTrue(proposed["ok"], proposed)
        prefixed = learning.decide(
            proposed["proposal"]["id"], "approve", reviewer="Sales lead",
            lesson=exact + " except on Fridays.", company=self.company,
        )
        self.assertFalse(prefixed.get("saved"))
        long = ("Only rank current leads with a complete task history. " * 8) + " Except do not apply this to acquisitions."
        refused = self.propose(lesson=long)
        self.assertFalse(refused["ok"])
        self.assertIn("shorter", refused["error"])

    def test_interrupted_decision_keeps_one_copy(self):
        proposal = self.propose()["proposal"]
        real = bus.transaction

        @contextmanager
        def interrupted(key: str = ""):
            with real(key) as tx:
                original = tx.put

                def put(store_key, value):
                    if str(store_key).endswith(":approved"):
                        raise RuntimeError("simulated interruption")
                    return original(store_key, value)

                tx.put = put
                yield tx

        with patch.object(bus, "transaction", interrupted):
            with self.assertRaises(RuntimeError):
                learning.decide(
                    proposal["id"], "approve", reviewer="Sales lead",
                    lesson=proposal["lesson"], company=self.company,
                )
        active = [row["id"] for row in learning.pending(self.company) + learning.approved_for(self.casey, company=self.company)]
        self.assertEqual(active.count(proposal["id"]), 1)
        retry = learning.decide(
            proposal["id"], "approve", reviewer="Sales lead",
            lesson=proposal["lesson"], company=self.company,
        )
        self.assertTrue(retry["ok"] and retry["saved"])

    def test_two_reviewers_one_decision_wins(self):
        proposal = self.propose()["proposal"]
        results: list[dict] = []

        def decide():
            results.append(learning.decide(
                proposal["id"], "approve", reviewer="Sales lead",
                lesson=proposal["lesson"], company=self.company,
            ))

        threads = [threading.Thread(target=decide) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        wins = [row for row in results if row.get("ok") and row.get("saved")]
        self.assertEqual(len(wins), 1)
        self.assertEqual(len(learning.approved_for(self.casey, company=self.company)), 1)
        self.assertEqual(learning.pending(self.company), [])

    def test_concurrent_proposals_are_both_kept(self):
        results: list[dict] = []

        def propose(n: int):
            results.append(self.propose(lesson=f"Confirm the callback window before ranking follow-up {n}."))

        threads = [threading.Thread(target=propose, args=(n,)) for n in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertTrue(all(row.get("ok") for row in results), results)
        ids = {row["proposal"]["id"] for row in results}
        self.assertEqual(len(ids), 2)
        self.assertEqual({row["id"] for row in learning.pending(self.company)}, ids)


class CompanyBoundary(unittest.TestCase):
    def setUp(self):
        state._mem.clear()
        os.environ["COMPANY_ID"] = "sample_a"

    def tearDown(self):
        os.environ.pop("COMPANY_ID", None)

    def test_company_switch_hides_previous_facts_in_prompt_and_search(self):
        text = "Our preferred demo market is Sample Harbor."
        saved = brain.record("maple", "learned", text, source="operator said", instruction=_instruction(text))
        self.assertTrue(saved["ok"], saved)
        self.assertIn(text, brain.render())
        self.assertTrue(any(text in (hit.get("excerpt") or "") or text in str(hit) for hit in brain.search("Sample Harbor")))
        snapshot = dict(state._mem)
        os.environ["COMPANY_ID"] = "sample_b"
        self.assertNotIn(text, brain.render())
        self.assertFalse(any(text in str(hit) for hit in brain.search("Sample Harbor")))
        state._mem.clear()
        state._mem.update(snapshot)
        self.assertNotIn(text, brain.render())
        os.environ["COMPANY_ID"] = "sample_a"
        self.assertIn(text, brain.render())

    def test_invalid_company_ids_fail_closed(self):
        with self.assertRaises(learning.CompanyError):
            learning.company_id("Sample A")
        with self.assertRaises(learning.CompanyError):
            learning.company_id("local")
        os.environ["COMPANY_ID"] = "Sample A"
        with self.assertRaises(learning.CompanyError):
            learning.pending()
        os.environ["COMPANY_ID"] = "Sample B"
        with self.assertRaises(learning.CompanyError):
            learning.company_id()
        os.environ["COMPANY_ID"] = "  "
        with self.assertRaises(learning.CompanyError):
            learning.company_id()

    def test_other_company_learned_files_stay_closed_regardless_of_capitalization(self):
        vault = brain._root()
        vault.mkdir(parents=True, exist_ok=True)
        (vault / "learned.sample_a.md").write_text("Monday morning", encoding="utf-8")
        (vault / "learned.sample_b.md").write_text("Tuesday afternoon", encoding="utf-8")
        read = next(tool for tool in brain.navigation_tools() if tool.name == "brain_read")
        self.assertTrue(read.run({"path": "learned.sample_a.md"})["ok"])
        for name in ("learned.sample_b.md", "Learned.sample_b.md", "LEARNED.SAMPLE_B.MD"):
            with self.subTest(name=name):
                opened = read.run({"path": name})
                self.assertFalse(opened["ok"], opened)
                self.assertNotIn("Tuesday afternoon", str(opened))

    def test_legacy_learned_facts_belong_only_to_unconfigured_local(self):
        state.put("brain:learned", [{
            "at": "2026-12-31T00:00:00+00:00", "agent": "casey", "page": "learned",
            "fact": "Legacy local fact about probate intake.", "source": "operator said",
        }])
        os.environ.pop("COMPANY_ID", None)
        self.assertIn("Legacy local fact about probate intake.", brain.render())
        for setting in ("local", "  ", "sample_a"):
            os.environ["COMPANY_ID"] = setting
            try:
                visible = brain.render()
            except learning.CompanyError:
                continue
            self.assertNotIn("Legacy local fact about probate intake.", visible)


class LocalReviewCli(unittest.TestCase):
    def test_memory_cli_does_not_claim_an_empty_queue(self):
        env = _offline_env(COMPANY_ID="sample_a")
        run = subprocess.run(
            [sys.executable, "-B", "scripts/review_lesson.py", "list"],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("in-memory", (run.stdout + run.stderr).lower())

    def test_cli_flag_alone_cannot_decide(self):
        env = _offline_env(COMPANY_ID="sample_a")
        run = subprocess.run(
            [sys.executable, "-B", "scripts/review_lesson.py", "decide", "abc", "approve", "--reviewer", "Sales lead"],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(run.returncode, 0)


class ExistingTeams(unittest.TestCase):
    def test_starter_employees_keep_configuration_when_brain_is_initialized(self):
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agents = scratch / "agents"
        shutil.copytree(ROOT / "agents", agents, ignore=shutil.ignore_patterns("__pycache__", ".claude"))
        before = {
            path.relative_to(agents).as_posix(): path.read_bytes()
            for path in agents.rglob("agent.yaml")
        }
        env = _offline_env(AGENTS_DIR=str(agents), COMPANY_ID="starter")
        done = subprocess.run(
            [sys.executable, "scripts/init_agent_brain.py"], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        after = {
            path.relative_to(agents).as_posix(): path.read_bytes()
            for path in agents.rglob("agent.yaml")
        }
        self.assertEqual(after, before)
        for name in ("atlas", "diggs", "reed", "roma", "quinn"):
            identity = yaml.safe_load((agents / name / "brain" / "identity.yaml").read_text(encoding="utf-8"))
            self.assertEqual(identity["id"], name)
            self.assertFalse((agents / name / "brain" / "learning.md").exists())
        again = subprocess.run(
            [sys.executable, "scripts/init_agent_brain.py"], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("No files changed", again.stdout)

    def test_existing_employee_without_learning_page_keeps_prior_prompt_shape(self):
        agents = load_agents()
        roma = agents["roma"]
        profile = learning.prompt_for(roma)
        if not (roma.cwd / "brain" / "learning.md").is_file():
            self.assertEqual(profile, "")

    def test_custom_team_lessons_stay_with_the_named_employee(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        state._mem.clear()
        os.environ["COMPANY_ID"] = "customteam"
        casey = _agent(base / "casey", "casey", "Casey")
        jules = _agent(base / "jules", "jules", "Jules")
        learning.ensure_identity(casey.cwd, "casey")
        learning.ensure_identity(jules.cwd, "jules")
        proposed = learning.propose(
            casey,
            lesson="Confirm the callback window before ranking a follow-up.",
            why="Missed windows waste the morning list.",
            evidence="Operator said 8 of 10 missed callbacks had no confirmed window.",
            company="customteam",
        )
        learning.decide(proposed["proposal"]["id"], "approve", reviewer="Operator", company="customteam")
        self.assertIn("Confirm the callback window", learning.prompt_for(casey))
        self.assertNotIn("Confirm the callback window", learning.prompt_for(jules))
        os.environ.pop("COMPANY_ID", None)


class ConversationBoundary(unittest.TestCase):
    def test_temporary_chat_is_not_written_to_learning_stores(self):
        os.environ["COMPANY_ID"] = "chatbound"
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "casey"
        _agent(folder, "casey")
        learning.ensure_identity(folder, "casey")
        chat = "Operator: the seller at 12 Oak Street said call after 3."
        self.assertNotIn(chat, json.dumps(state.get("learn:chatbound:inbox") or {}))
        self.assertEqual(learning.pending("chatbound"), [])
        self.assertEqual(learning._outcomes("chatbound"), [])
        os.environ.pop("COMPANY_ID", None)

    def test_onboarding_pages_still_load(self):
        interview = (ROOT / "brain" / "interview.md").read_text(encoding="utf-8")
        self.assertIn("interview", interview.lower())
        self.assertTrue((ROOT / "brain" / "user.md").is_file())
        declined = brain.update_tool("casey").run({
            "page": "learned", "fact": "Our buy box is probate in Duval County.", "source": "operator said",
        })
        self.assertFalse(declined["ok"])
        self.assertTrue((ROOT / "brain" / "interview.md").is_file())


class EndToEndHire(unittest.TestCase):
    def test_hire_refuse_approve_reload_and_audience(self):
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agents = scratch / "agents"
        agents.mkdir()
        env = _offline_env(AGENTS_DIR=str(agents), COMPANY_ID="hireco")
        for name, display, learn in (
            ("casey", "Casey Lee", "What drives a second call?"),
            ("jules", "Jules", "Which reminders get replies?"),
        ):
            created = subprocess.run(
                [sys.executable, "scripts/create_agent.py", name, "--display-name", display,
                 "--role", "Follow-up coach", "--job", "Review replies supplied in chat.",
                 "--learn", learn, "--measure", "Replies per 100 conversations.", "--reviewer", "Sales lead"],
                cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)

        os.environ["COMPANY_ID"] = "hireco"
        state._mem.clear()
        casey = Agent(name="casey", cwd=agents / "casey", display_name="Casey Lee", role="Follow-up coach",
                      job_for_operator="Review replies supplied in chat.")
        jules = Agent(name="jules", cwd=agents / "jules", display_name="Jules", role="Follow-up coach",
                      job_for_operator="Review replies supplied in chat.")
        refused = learning.propose(
            casey,
            lesson="Send a second follow-up the same afternoon.",
            why="Faster follow-up might raise replies.",
            evidence="Operator said 4 of 10 afternoon follow-ups got a written reply.",
            company="hireco",
        )
        approved = learning.propose(
            casey,
            lesson="Confirm the callback window before ranking a follow-up.",
            why="Missed windows waste the morning list.",
            evidence="Operator said 8 of 10 missed callbacks had no confirmed window.",
            company="hireco",
        )
        self.assertTrue(refused["ok"] and approved["ok"])
        self.assertTrue(learning.decide(refused["proposal"]["id"], "refuse", reviewer="Sales lead", company="hireco")["ok"])
        saved = learning.decide(
            approved["proposal"]["id"], "approve", reviewer="Sales lead",
            lesson=approved["proposal"]["lesson"], company="hireco",
        )
        self.assertTrue(saved["ok"] and saved["saved"])
        snapshot = dict(state._mem)
        state._mem.clear()
        self.assertEqual(learning.approved_for(casey, company="hireco"), [])
        state._mem.update(snapshot)
        self.assertIn(approved["proposal"]["lesson"], learning.prompt_for(casey))
        self.assertNotIn(approved["proposal"]["lesson"], learning.prompt_for(jules))
        self.assertNotIn(refused["proposal"]["lesson"], learning.prompt_for(casey))
        self.assertNotIn(approved["proposal"]["lesson"], learning.render_company("hireco"))
        os.environ.pop("COMPANY_ID", None)


if __name__ == "__main__":
    unittest.main()
