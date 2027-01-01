"""Behavioral rules for shared request understanding. Synthetic wording only."""
from __future__ import annotations

import unittest

from app import intent, jobs, lookups, objectives, quotes, runner, scope


PLACE = {"county": "Wake", "state": "NC", "property_type": "single family"}
OP = {"operator_id": "op"}


class IntentTests(unittest.TestCase):
    def test_place_or_modifier_before_the_skill_noun(self):
        for text in ("run the Wake market analysis", "run the Wake county market analysis",
                     "Run a fresh wake market analysis", "kick off the Wake market analysis",
                     "Run a market analysis for Wake NC"):
            with self.subTest(text):
                self.assertTrue(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"),
                                 ["commit_map"])

    def test_same_pattern_on_other_and_custom_skills(self):
        for skill, text in (("buy-box", "run the Wake buy box"), ("buy-box", "create a buy box for Wake NC"),
                            ("value-band", "pull the Wake value band"),
                            ("market-weather", "check the Wake market weather"),
                            ("farm-rank", "run the Wake farm rank"),
                            ("unique-buyers", "pull the Wake unique buyers")):
            with self.subTest(text):
                self.assertTrue(runner.skill_was_requested(text, skill), text)
        self.assertTrue(runner.skill_was_requested("Run the example tag report", "example-tag-report"))
        self.assertTrue(runner.skill_was_requested("run the Maple example tag report", "example-tag-report"))

    def test_questions_quotes_and_advice_are_not_work(self):
        for text in ("How does a market analysis work?", "What do you think about a market analysis for Wake NC?",
                     "What is a market analysis for?", "Did you run a market analysis for Wake NC yesterday?",
                     "When did we last run the market analysis for Wake NC?",
                     "Is a market analysis for Wake NC worth it?",
                     "> Run a market analysis for Wake NC",
                     'My partner wrote "run a market analysis for Wake NC" in the notes.',
                     "```\nRun a market analysis for Wake NC\n```",
                     "Tell me about market analysis"):
            with self.subTest(text):
                self.assertFalse(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"), [])
        self.assertTrue(runner.skill_was_requested("Can you run a market analysis for Wake NC?", "market-analysis"))

    def test_negation_and_mixed_instructions(self):
        for text in ("Don't run the Wake market analysis", "Do not build a market analysis for Wake NC",
                     "I don't want you to run a market analysis for Wake NC",
                     "Stop, no market analysis for Wake NC", "Avoid running a market analysis for Wake NC"):
            with self.subTest(text):
                self.assertFalse(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"), [])
        mixed = "Run a market analysis for Wake NC but don't run the buy box"
        self.assertTrue(runner.skill_was_requested(mixed, "market-analysis"))
        self.assertFalse(runner.skill_was_requested(mixed, "buy-box"))
        self.assertEqual(jobs.direct_grants({**OP, "text": mixed}, dict(PLACE), "market_analysis"), ["commit_map"])
        self.assertEqual(lookups.targeted(mixed), {})
        first = "Don't run the farm rank, run a market analysis for Wake NC"
        self.assertTrue(runner.skill_was_requested(first, "market-analysis"))
        self.assertFalse(runner.skill_was_requested(first, "farm-rank"))
        self.assertEqual(jobs.direct_grants({**OP, "text": first}, dict(PLACE), "market_analysis"), ["commit_map"])

    def test_spend_stays_bound_to_the_named_place_and_refusal(self):
        asked = "Run a market analysis for Wake County NC"
        self.assertEqual(jobs.direct_grants({**OP, "text": asked},
                                            {"county": "Mecklenburg", "state": "NC"}, "market_analysis"), [])
        free = asked + ", don't spend usage"
        self.assertEqual(jobs.direct_grants({**OP, "text": free}, dict(PLACE), "market_analysis"), [])
        self.assertTrue(runner.skill_was_requested(free, "market-analysis"))

    def test_follow_ups_reuse_and_choice_are_shared_readings(self):
        self.assertTrue(intent.continues("Send the list to Quinn to update the statuses",
                                         "filter Wake County and sold properties"))
        self.assertTrue(intent.reuses_saved("give me that out of a csv"))
        self.assertTrue(intent.recalls("what was the buy box then"))
        self.assertTrue(intent.waiting_choice("then ill choose which list to make a buy box from"))
        self.assertFalse(intent.continues("Run a market analysis for Durham NC",
                                          "Show me every SiftMap property in Wake County NC"))

    def test_no_lookups_still_tracks_outcomes_without_live_reads(self):
        text = ("Look through my records and sold properties in Wake County and see which sold properties "
                "are in my records. Mark them as sold and send those to Roma to audit. No lookups.")
        goal = objectives.contract(text)
        self.assertTrue(goal.get("outcomes"), goal)
        self.assertEqual(goal["required_data"], [])
        board = "Atlas, get every address across every phase of the Lead Management board. No account access."
        self.assertEqual(objectives.contract(board)["required_data"], [])

    def test_choice_request_tracks_the_handoff(self):
        text = ("I want to see if you can handoff to quinn cleanly a filter preset for a buy box.\n\n"
                "Run a market analysis for Wake NC and then ill choose which list to make a buy box from")
        goal = objectives.contract(text)
        kinds = {item["kind"] for item in goal.get("outcomes") or []}
        self.assertIn("buy_box", kinds)
        self.assertTrue(any(item.get("choice") for item in goal.get("outcomes") or []))

    def test_quoted_command_is_not_own_words(self):
        self.assertEqual(quotes.own_words("> Run a market analysis for Wake NC"), "")
        self.assertFalse(intent.execute('Someone said "run a market analysis for Wake NC"',
                                        r"market\s+analysis"))

    def test_unexpected_advice_and_aside_wording(self):
        for text in ("Should we run a market analysis for Wake NC?",
                     "Do you think we should run a market analysis for Wake NC?",
                     "Would it make sense to run a market analysis for Wake NC?",
                     "I'm thinking about a market analysis for Wake NC"):
            with self.subTest(text):
                self.assertTrue(intent.discussion(text), text)
                self.assertFalse(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"), [])
        aside = "Run a market analysis for Wake NC. I'm curious what you'll find."
        self.assertFalse(intent.discussion(aside))
        self.assertTrue(runner.skill_was_requested(aside, "market-analysis"))
        self.assertEqual(jobs.direct_grants({**OP, "text": aside}, dict(PLACE), "market_analysis"), ["commit_map"])

    def test_generic_follow_ups_are_not_saved_row_reuse(self):
        for text in ("What did we just discuss?", "What did that audit say in one short sentence?",
                     "Have Roma review that note.", "Run that again."):
            with self.subTest(text):
                self.assertFalse(intent.reuses_saved(text), text)
                self.assertFalse(intent.recalls(text), text)
        self.assertTrue(intent.reuses_saved("give me that out of a csv"))
        self.assertTrue(intent.recalls("what was the buy box then"))
        self.assertFalse(intent.continues("Run that again.", "Show me every SiftMap property in Wake County NC"))

    def test_a_lone_handoff_or_buy_box_stays_off_the_outcome_tracker(self):
        self.assertEqual(objectives.contract("Have Roma review that note.").get("outcomes") or [], [])
        self.assertEqual(objectives.contract("Build a buy box for Wake County NC").get("outcomes") or [], [])
        both = "Search SiftMap for all absentee homes in Wake County NC and then create a SiftMap filter for them"
        self.assertEqual(objectives.contract(both)["required_data"], ["siftmap"])

    def test_declining_custom_work_is_not_a_lookup_limit(self):
        mixed = "Run the Maple example tag report but don't run the Juniper callback list"
        self.assertTrue(runner.skill_was_requested("Run the Maple example tag report", "example-tag-report"))
        self.assertEqual(lookups.targeted("Don't run the example tag report"), {})
        self.assertTrue(intent.skill_only_limit("the example tag report"))
        self.assertFalse(intent.skill_only_limit("our tags"))
        self.assertTrue(runner.skill_was_requested(mixed, "example-tag-report"))
        self.assertFalse(runner.skill_was_requested(mixed, "juniper-callback-list"))

    def test_advice_never_grants_spend(self):
        self.assertEqual(jobs.direct_grants({**OP, "text": "Should we run a market analysis for Wake NC?"},
                                            dict(PLACE), "market_analysis"), [])
        self.assertTrue(intent.waiting_choice("Run a market analysis for Wake NC and then I'll choose which list"))

    def test_an_imperative_to_a_teammate_is_work_not_a_question(self):
        for text in ("Have Roma run comps.", "Have Roma run comps and Diggs check our record.",
                     "Have Maple run the example tag report"):
            with self.subTest(text):
                self.assertFalse(intent.discussion(text), text)
        self.assertTrue(runner.skill_was_requested("Have Roma run comps.", "real-estate-comping"))
        self.assertTrue(runner.skill_was_requested("Have Maple run the example tag report", "example-tag-report"))
        self.assertTrue(intent.discussion("Have you run comps?"))
        self.assertFalse(runner.skill_was_requested("Have you run comps?", "real-estate-comping"))

    def test_a_question_that_is_the_work_still_runs(self):
        market = "Where should we market in Wake County NC?"
        self.assertTrue(runner.skill_was_requested(market, "market-analysis"), market)
        self.assertEqual(jobs.direct_grants({**OP, "text": market}, dict(PLACE), "market_analysis"), ["commit_map"])
        self.assertTrue(runner.skill_was_requested("How did we do yesterday?", "kpi-engine"))
        self.assertFalse(runner.skill_was_requested("What do you think about where we should market?",
                                                    "market-analysis"))
        self.assertEqual(jobs.direct_grants({**OP, "text": "What do you think about where we should market?"},
                                            dict(PLACE), "market_analysis"), [])
        self.assertFalse(runner.skill_was_requested("How did we do on that offer?", "kpi-engine"))
        self.assertTrue(runner.skill_was_requested(
            "Which zip code had the most amount of transactions in it?",
            "datasift-account", prior="how many investor transactions in Citrus County"))
        self.assertTrue(runner.skill_was_requested(
            "Roma, are you pulling that information?",
            "datasift-account", prior="investor transactions in Citrus County"))
        self.assertFalse(objectives.held("Where should we market in Wake County NC?"))
        self.assertTrue(objectives.held("Should we run a market analysis for Wake NC?"))
        self.assertFalse(intent.execute_any("Don't run a market analysis for Wake NC"))
        self.assertFalse(intent.execute_any("Ask Roma and Diggs what they would do. No lookups."))

    def test_idiomatic_requests_are_not_refusals(self):
        for text in ("Don't forget to run a market analysis for Wake NC",
                     "Why don't you run a market analysis for Wake NC",
                     "Can't you run a market analysis for Wake NC?",
                     "No rush, run a market analysis for Wake NC"):
            with self.subTest(text):
                self.assertFalse(intent.declined(text, r"market\s+analysis"), text)
                self.assertTrue(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"),
                                 ["commit_map"])
        self.assertTrue(intent.declined("Don't run a market analysis for Wake NC", r"market\s+analysis"))
        self.assertTrue(intent.discussion("Why don't you think we should run a market analysis for Wake NC?"))
        self.assertFalse(runner.skill_was_requested(
            "Why don't you think we should run a market analysis for Wake NC?", "market-analysis"))

    def test_a_take_back_cancels_the_request(self):
        cancelled = "Run a market analysis for Wake NC. Actually, never mind."
        self.assertEqual(intent.live(cancelled), "")
        self.assertFalse(runner.skill_was_requested(cancelled, "market-analysis"))
        self.assertEqual(jobs.direct_grants({**OP, "text": cancelled}, dict(PLACE), "market_analysis"), [])
        restarted = "Never mind. Run a market analysis for Wake NC"
        self.assertTrue(runner.skill_was_requested(restarted, "market-analysis"))
        self.assertEqual(jobs.direct_grants({**OP, "text": restarted}, dict(PLACE), "market_analysis"),
                         ["commit_map"])
        self.assertFalse(intent.declined("Don't forget to run a market analysis for Wake NC",
                                         r"market\s+analysis"))

    def test_an_unclear_request_does_not_start_live_work(self):
        for text in ("I'm thinking about Wake County.", "Maybe later.", "That one, I guess."):
            with self.subTest(text):
                self.assertEqual(objectives.contract(text)["required_data"], [], text)
                self.assertFalse(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"), [])

    def test_spend_binds_to_the_complete_named_market(self):
        orange = {"county": "Orange", "state": "FL", "property_type": "single family"}
        diego = {"county": "San Diego", "state": "CA", "property_type": "single family"}
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Orange County FL"},
                                            dict(orange), "market_analysis"), ["commit_map"])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Orange County FL"},
                                            {"county": "Orange", "state": "CA"}, "market_analysis"), [])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for San Diego County CA"},
                                            dict(diego), "market_analysis"), ["commit_map"])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for San Diego County CA"},
                                            {"county": "San Mateo", "state": "CA"}, "market_analysis"), [])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run the Wake market analysis"},
                                            {"county": "Mecklenburg", "state": "NC"}, "market_analysis"), [])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run the Wake market analysis"},
                                            dict(PLACE), "market_analysis"), ["commit_map"])
        self.assertTrue(intent.place_mismatch("run the Maple example tag report",
                                              {"county": "Juniper", "state": "NC"}))
        self.assertFalse(intent.place_mismatch("run the Maple example tag report",
                                               {"county": "Maple", "state": "NC"}))

    def test_market_suffix_case_does_not_change_usage(self):
        for state in ("FL", "fl", "Fl", "Florida", "florida"):
            text = f"Run a market analysis for orange county {state}"
            with self.subTest(state=state):
                self.assertTrue(intent.place_mismatch(text, {"county": "Orange", "state": "CA"}))
                self.assertFalse(intent.place_mismatch(text, {"county": "Orange", "state": "FL"}))
        self.assertFalse(intent.place_mismatch("Run a market analysis for Orange County in Florida",
                                               {"county": "Orange", "state": "FL"}))

    def test_window_words_are_not_format_only(self):
        prior = "Show me properties sold in the last 12 months"
        self.assertEqual(intent.windows("last three months"), intent.windows("last 3 months"))
        self.assertEqual(intent.windows("last twelve months"), intent.windows("last year"))
        for span in ("three months", "six months", "twenty-four months", "few months"):
            text = f"Show me the same list as a csv for only the last {span}"
            self.assertFalse(intent.reuses_saved(text, prior), span)
            self.assertFalse(intent.saved_covers(text, [{"id": "list", "scope": {"last_months": 12}}],
                                                 {"dataset": "list"}, prior), span)

    def test_price_book_read_does_not_ask_for_an_estimate(self):
        for text in ("Show my rehab price book", "Get the rehab prices", "Pull my rehab pricing"):
            self.assertFalse(runner.skill_was_requested(text, "rehab-estimator"), text)
        self.assertTrue(runner.skill_was_requested("Run rehab for 12 Oak St", "rehab-estimator"))

    def test_spelled_out_states_bind_the_complete_market(self):
        missed, rejected = [], []
        for code, name in scope.STATE_NAMES.items():
            if code == "DC":
                continue
            text = f"Run a market analysis for Orange County, {name}"
            wrong = {"county": "Orange", "state": "CA" if code != "CA" else "FL"}
            if not intent.place_mismatch(text, wrong):
                missed.append(name)
            if intent.place_mismatch(text, {"county": "Orange", "state": code}):
                rejected.append(name)
            if intent.place_mismatch(text, {"county": "Orange", "state": name}):
                rejected.append(name)
        self.assertFalse(missed or rejected, f"missed {missed}, rejected {rejected}")
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Orange County, Florida"},
                                            {"county": "Orange", "state": "CA"}, "market_analysis"), [])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Orange County, Florida"},
                                            {"county": "Orange", "state": "FL"}, "market_analysis"), ["commit_map"])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Orange County, Florida"},
                                            {"county": "Orange", "state": "Florida"}, "market_analysis"),
                         ["commit_map"])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Washington County, Oregon"},
                                            {"county": "Washington", "state": "TN"}, "market_analysis"), [])
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Orange County, North Carolina"},
                                            {"county": "Orange", "state": "NC"}, "market_analysis"), ["commit_map"])
        self.assertTrue(intent.place_mismatch("Run the Maple example tag report for Orange County, Florida",
                                              {"county": "Orange", "state": "CA"}))
        self.assertFalse(intent.place_mismatch("Run the Maple example tag report for Orange County, Florida",
                                               {"county": "Orange", "state": "FL"}))
        self.assertTrue(intent.named_place("Run a market analysis for Washington").get("ambiguous"))
        self.assertEqual(jobs.direct_grants({**OP, "text": "Run a market analysis for Washington"},
                                            {"county": "Washington", "state": "TN"}, "market_analysis"), [])
        underwrite = "Underwrite 100 Sample Street, Raleigh, NC 27601"
        self.assertFalse(intent.place_mismatch(underwrite, {"address": "100 Sample Street, Raleigh, NC 27601"}))
        self.assertEqual(jobs.direct_grants({**OP, "text": underwrite},
                                            {"address": "100 Sample Street, Raleigh, NC 27601"}, "underwrite"),
                         ["commit_map", "post"])

    def test_advice_history_and_how_to_are_not_execution(self):
        for text in ("Can you tell me if I should run a market analysis for Wake County NC?",
                     "Please tell me when you last ran a market analysis for Wake County NC",
                     "Could you explain how to run a market analysis for Wake County NC?",
                     "Could you explain how to run the Maple example tag report?",
                     "Please tell me when you last ran the Maple example tag report"):
            with self.subTest(text):
                self.assertTrue(intent.about(text), text)
                self.assertFalse(runner.skill_was_requested(text, "market-analysis"), text)
                self.assertFalse(runner.skill_was_requested(text, "example-tag-report"), text)
                self.assertEqual(jobs.direct_grants({**OP, "text": text}, dict(PLACE), "market_analysis"), [])
        self.assertTrue(runner.skill_was_requested("Can you run a market analysis for Wake County NC?",
                                                   "market-analysis"))
        self.assertEqual(jobs.direct_grants({**OP, "text": "Can you run a market analysis for Wake County NC?"},
                                            dict(PLACE), "market_analysis"), ["commit_map"])
        self.assertTrue(runner.skill_was_requested("Can you run the Maple example tag report?",
                                                   "example-tag-report"))
        self.assertTrue(runner.skill_was_requested("Where should we market in Wake County NC?",
                                                   "market-analysis"))
        self.assertTrue(runner.skill_was_requested("How did we do yesterday?", "kpi-engine"))

    def test_saved_rows_are_reused_only_for_the_same_request(self):
        prior = "Show me every SiftMap property in Wake County NC as a csv"
        self.assertTrue(intent.reuses_saved("give me that out of a csv", prior))
        self.assertTrue(intent.continues("give me that out of a csv", prior))
        for text in ("Show me every SiftMap property in Durham County NC as a csv",
                     "Start a new search for Orange County FL and send me the results as a csv",
                     "Show me every SiftMap property in Maple as a csv"):
            with self.subTest(text):
                self.assertFalse(intent.reuses_saved(text, prior), text)
                self.assertFalse(intent.continues(text, prior), text)
                self.assertFalse(intent.same_scope(text, prior), text)
        self.assertFalse(intent.reuses_saved("Show me every SiftMap property in Wake County NC as a csv", prior))
        self.assertFalse(intent.same_scope("Search Wake County sold properties over 12 months",
                                           "Search Wake County sold properties over 6 months"))
        self.assertFalse(intent.continues("Search Wake County sold properties over 12 months",
                                          "Search Wake County sold properties over 6 months"))
        twelve = "Show me SiftMap properties in my account sold in the last 12 months in Wake County NC as a CSV"
        self.assertTrue(intent.reuses_saved("Show me the same list as a csv", twelve))
        self.assertTrue(intent.same_scope("Show me the same list as a csv", twelve))
        for months in (3, 6, 24):
            follow = f"Show me the same list as a csv for only the last {months} months"
            with self.subTest(follow):
                self.assertFalse(intent.same_scope(follow, twelve), follow)
                self.assertFalse(intent.reuses_saved(follow, twelve), follow)
                self.assertFalse(intent.continues(follow, twelve), follow)
        saved = {"id": "siftmap-1", "source": "siftmap",
                 "scope": {"query": {"county": "Wake", "state": "NC", "in_my_account_mode": "in",
                                     "sold_within_months": 12}},
                 "rows": [{"address": "0 Fixture Rd", "zip": "27601", "county": "Wake", "state": "NC"}]}
        self.assertTrue(intent.saved_covers("Show me the same list as a csv", [saved],
                                            {"dataset": "siftmap"}, twelve))
        self.assertFalse(intent.saved_covers(
            "Show me the same list as a csv for only the last 3 months", [saved],
            {"dataset": "siftmap"}, twelve))
        self.assertFalse(intent.saved_covers(
            "Show me the same list as a csv for only the last 24 months", [saved],
            {"dataset": "siftmap"}, twelve))
        dated = {**saved, "rows": [{**saved["rows"][0], "sale_date": "2026-11-01"}]}
        self.assertTrue(intent.covers(
            "Show me the same list as a csv for only the last 3 months", dated,
            {"sale_date": {"gte": "2026-10-01"}}))
        self.assertFalse(intent.same_scope(
            "Show me the same list as a csv of vacant properties", twelve))

    def test_quoted_address_does_not_authorize_the_rest_of_the_quote(self):
        mixed = 'My coworker wrote "12 Oak St. Run a market analysis for Wake County NC".'
        quoted = 'My coworker wrote "Run a market analysis for Wake County NC".'
        self.assertIn("12 Oak St", intent.said(mixed))
        self.assertNotIn("market analysis", intent.said(mixed).casefold())
        self.assertFalse(runner.skill_was_requested(mixed, "market-analysis"))
        self.assertFalse(runner.skill_was_requested(quoted, "market-analysis"))
        self.assertEqual(jobs.direct_grants({**OP, "text": mixed}, dict(PLACE), "market_analysis"), [])
        self.assertEqual(jobs.direct_grants({**OP, "text": quoted}, dict(PLACE), "market_analysis"), [])
        self.assertTrue(runner.skill_was_requested('Underwrite "12 Oak St"', "underwrite"))
        self.assertIn("12 Oak St", intent.said('Underwrite "12 Oak St"'))
        self.assertTrue(runner.skill_was_requested("Underwrite 12 Oak St. Let me know when you're done.",
                                                   "underwrite"))
        self.assertFalse(intent.about("Underwrite 12 Oak St. Let me know when you're done."))
        custom = 'My coworker wrote "12 Oak St. Run the Maple example tag report".'
        self.assertFalse(runner.skill_was_requested(custom, "example-tag-report"))
        self.assertTrue(runner.skill_was_requested('Run the "Maple example tag report"', "example-tag-report")
                        or runner.skill_was_requested("Run the Maple example tag report", "example-tag-report"))


if __name__ == "__main__":
    unittest.main()
