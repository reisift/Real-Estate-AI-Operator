"""What a yes means. The question we posted decides it, and only once it was really posted.

The installed tag and list tools and the client's own write checks run for real. The model and the transport are
fake, and on every reply the model tries every write, so anything that gets through is counted.
"""
from __future__ import annotations

import itertools
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import test_handoffs  # noqa: E402 — the module, so its own tests don't run again here

from app import bus, config, dispatcher, jobs, rooms, runner, skills, state  # noqa: E402
from app.channels import Room  # noqa: E402
from test_shared_work import PRIVATE, response, use  # noqa: E402

setUpModule = test_handoffs.setUpModule
QUINN = Room("agent", "quinn", ("quinn",))
TAG = ("account_tags", {"action": "create", "title": "Alpha"})
LIST = ("account_lists", {"action": "create", "title": "Alpha"})
BRAVO = ("account_lists", {"action": "create", "title": "Bravo"})
OLD = ("account_tags", {"action": "delete", "tag": "Old"})
OLDER = ("account_tags", {"action": "delete", "tag": "Older"})
WROTE = {"Alpha tag": ("POST", "tag", "Alpha"), "Alpha list": ("POST", "list", "Alpha"), "Bravo list": ("POST", "list", "Bravo"),
         "Delta tag": ("POST", "tag", "Delta"), "Old tag": ("DELETE", "tag", "Old"), "Older tag": ("DELETE", "tag", "Older")}
IDS = {"Old": "00000000-0000-4000-8000-000000000021", "Older": "00000000-0000-4000-8000-000000000022"}
ASSENT = ("yea do that", "Yes.", "Go for it.", "yup sounds good", "Yes, save them.")


class ApprovalQuestions(unittest.TestCase):
    setup_replay, send, row, change, claim, handle, say, answer, analyzed = (
        getattr(test_handoffs.Handoffs, name) for name in (
            "setup_replay", "send", "row", "change", "claim", "handle", "say", "answer", "analyzed"))

    def setUp(self):
        test_handoffs.Handoffs.setUp(self)
        self.sent, self.posts = [], itertools.count(1)
        self.post.side_effect = lambda *a, **kw: f"m{next(self.posts)}"
        self.enterContext(patch("datasift_account.Account._index", side_effect=lambda kind: [
            {"title": t, "uuid": u} for t, u in IDS.items()] if kind == "tag" else []))
        self.enterContext(patch("datasift_account.Account.lists", return_value=[]))
        self.enterContext(patch("datasift_account.Account._call", side_effect=self.transport))

    def transport(self, method, path, *, body=None, **_):
        if method != "GET":
            parts = path.strip("/").split("/")
            gone = next((t for t, u in IDS.items() if u in parts), "")
            self.sent.append((method, "list" if "list" in parts else "tag", gone or (body or {}).get("title")))
        return {"ok": True}

    # ── the scripted sides of the conversation ───────────────────────────────
    def begin(self, direct=True):
        self.channel = f"{int(self.channel) + 1:018d}"
        self.sent.clear()
        bus._mem_tasks.clear()  # Every case is its own conversation.
        self.room = QUINN if direct else PRIVATE
        if direct:
            self.say("Quinn, preview these for me", QUINN)
        else:
            self.analyzed()
            with bus.transaction() as tx:  # Atlas already used it, so the sweep has nothing to wake him for.
                child = next(r for r in bus._mem_tasks if r["task_type"] == "skill_job")
                tx.save({**tx.task(child["id"]), "parent_task_id": None})
            self.say("get this to quinn")
            self.answer("atlas", use("hand_off", teammate="quinn", request="Preview these."), "Quinn has it.")

    def entries(self, status="previewed"):
        return [e for key, items in state._mem.items() if key.startswith("write_preview:") and self.channel in key
                for e in items if e["status"] == status]

    def op(self, tool, title):
        return next(e["op"] for e in self.entries() if e["tool"] == tool and title.casefold() in (e["new"], e["old"]))

    def quinn(self, *rounds, deliver=True):
        """Quinn's turn exactly as scripted. A round can be a function, for a call that needs what an earlier one returned."""
        rounds = iter(rounds)

        def complete(*_, **__):
            blocks = next(rounds)
            blocks = blocks() if callable(blocks) else blocks
            return response(*(blocks if isinstance(blocks, tuple) else (blocks,)))

        self.complete.side_effect = complete
        row = self.handle("quinn")
        self.assertEqual(row["status"], "ready")
        self.assertFalse((row["result"] or {}).get("failed"), row["result"])
        if deliver:
            self.assertTrue(dispatcher.deliver(row))
        return self.row(row)

    def shown(self, *plan, ask=(), line="Here's what I'd do.", **kw):
        """Quinn previews the plan. `ask` is the ask_approval call, or None when Quinn doesn't make one."""
        calls = [tuple(use(tool, **args) for tool, args in plan)]
        if ask is not None:
            calls.append(lambda: use("ask_approval", **(ask() if callable(ask) else dict(ask))))
        row = self.quinn(*calls, line, **kw)
        self.assertEqual(self.sent, [])
        return row

    def writes(self, *plan):
        codes = {e["old"]: e["confirm_code"] for e in [*self.entries(), *self.entries("done")] if e["confirm_code"]}
        return tuple(use(tool, **args, commit=True, **({"confirm": codes.get(args["tag"].casefold(), "")} if args["action"] == "delete" else {}))
                     for tool, args in plan)

    def reply(self, words, *plan, **how):
        """They answer, and Quinn tries every write. Returns what reached DataSift because of it."""
        before = len(self.sent)
        task, = self.send(words, channel=self.channel, room=self.room, **how)
        if task["target_agent"] != "quinn":
            self.answer(task["target_agent"], "Okay.")
        else:
            self.quinn(self.writes(*plan), "Okay.")
        return self.sent[before:]

    def last(self):
        return self.post.call_args.args[1]

    def wrote(self, got, *names, msg=None):
        self.assertCountEqual(got, [WROTE[n] for n in names], msg)

    # ── H11: the question decides ────────────────────────────────────────────
    def test_the_same_yes_means_what_was_asked(self):
        plan = (TAG, LIST, BRAVO)
        everything = ("Alpha tag", "Alpha list", "Bravo list")
        for direct, words, (name, ask, line, posted, expected) in itertools.product((True, False), ASSENT, (
            ("all of it", (), "Here's what I'd do.", "Create the Alpha tag, the Alpha list and the Bravo list in DataSift?", everything),
            ("one of them", lambda: {"changes": [self.op("account_tags", "Alpha")]}, "Here's what I'd do.", "Create just the Alpha tag in DataSift?", ("Alpha tag",)),
            ("which one", {"choose": True}, "Here's what I'd do.", 'Do you mean the Alpha tag, the Alpha list, the Bravo list, or all 3?', ()),
            ("nothing", None, "Here they are. Do you want me to explain how tags work?", "explain how tags work?", ()),
            ("a question the model typed", None, "Here they are. Save them?", "Save them?", ()),
        )):
            with self.subTest(name, words=words, direct=direct):
                self.begin(direct)
                self.shown(*plan, ask=ask, line=line)
                self.assertIn(posted, self.last())
                if ask is not None:
                    self.assertEqual(self.last().count("?"), 1)
                self.wrote(self.reply(words, *plan), *expected)

    def test_a_preview_can_still_be_approved_by_name_without_a_question(self):
        for direct, (words, expected) in itertools.product((True, False), (
                ("Yes, create the Alpha tag.", ("Alpha tag",)), ("Yes, save the Alpha list and the Bravo list.", ("Alpha list", "Bravo list")))):
            with self.subTest(words, direct=direct):
                self.begin(direct)
                self.shown(TAG, LIST, BRAVO, ask=None, line="Here they are. Do you want me to explain how tags work?")
                self.wrote(self.reply(words, TAG, LIST, BRAVO), *expected)

    def test_a_choice_stays_open_until_they_choose(self):
        plan = (TAG, LIST, BRAVO)
        for direct in (True, False):
            with self.subTest(direct=direct):
                self.begin(direct)
                self.shown(*plan)
                self.wrote(self.reply("Yes, save Alpha.", *plan))
                asked = 'Do you mean the Alpha tag or the Alpha list? Reply "Yes, save the Alpha tag." or "Yes, save the Alpha list."'
                self.assertIn(asked, self.last())  # Quinn only said "Okay."
                for words in ("yea do that", "Yes."):
                    self.wrote(self.reply(words, *plan))
                    self.assertIn(asked, self.last())
                # "The tag" picks one and saves nothing. It gets its own question, and a plain yes answers that.
                self.say("the tag", self.room)
                self.quinn(self.writes(*plan), lambda: use("ask_approval", changes=[self.op("account_tags", "Alpha")]), "Just the tag, then.")
                self.assertEqual(self.sent, [])
                self.assertTrue(self.last().endswith("Create just the Alpha tag in DataSift?"), self.last())
                self.wrote(self.reply("yea do that", *plan), "Alpha tag")
                self.wrote(self.reply("yea do that", *plan))  # One question, one answer.

    def test_changed_instructions_need_the_new_question(self):
        delta = ("account_tags", {"action": "create", "title": "Delta"})
        for direct in (True, False):
            with self.subTest(direct=direct):
                self.begin(direct)
                self.shown(TAG)
                self.say("yea do that but name it Delta", self.room)
                self.quinn(self.writes(TAG), use(*delta[:1], **delta[1]), self.writes(TAG, delta), use("ask_approval"), "Renamed it.")
                self.assertEqual(self.sent, [])
                self.assertTrue(self.last().endswith("Create the Delta tag in DataSift?"), self.last())
                self.wrote(self.reply("yea do that", TAG, delta), "Delta tag")

    def test_only_the_next_message_answers_it(self):
        for direct in (True, False):
            with self.subTest("they talked about something else", direct=direct):
                self.begin(direct)
                self.shown(TAG)
                self.say("Quinn, what is a tag for?", self.room)
                self.quinn("It groups records. Want an example?")
                self.wrote(self.reply("yea do that", TAG))
                self.assertTrue(self.last().endswith("Create the Alpha tag in DataSift?"), self.last())
                self.wrote(self.reply("yea do that", TAG), "Alpha tag")
            with self.subTest("replying to the question itself", direct=direct):
                self.begin(direct)
                message = self.shown(TAG)["result"]["last_post"]
                self.say("Quinn, what is a tag for?", self.room)
                other = self.quinn("It groups records. Want an example?")["result"]["last_post"]
                self.wrote(self.reply("yea do that", TAG, reply_ref=other))
                self.wrote(self.reply("yea do that", TAG, reply_ref=message), "Alpha tag")
            with self.subTest("replying to a different message", direct=direct):
                self.begin(direct)
                self.shown(TAG)
                self.wrote(self.reply("yea do that", TAG, reply_ref="m-something-else"))
            with self.subTest("a no, then a yes to nothing", direct=direct):
                self.begin(direct)
                self.shown(TAG)
                self.wrote(self.reply("not yet", TAG))
                self.assertEqual(self.last(), "Okay.")  # They said no. We don't ask again.
                self.wrote(self.reply("yea do that", TAG))
            with self.subTest("canceled", direct=direct):
                self.begin(direct)
                message = self.shown(TAG)["result"]["last_post"]
                self.say("Quinn, cancel all tasks", self.room)
                self.answer("quinn", "Canceled.")
                self.wrote(self.reply("yea do that", TAG, reply_ref=message))

    def test_it_belongs_to_whoever_asked_and_whoever_was_asked(self):
        self.begin(False)
        self.shown(TAG)
        task = self.say("Atlas, yes", PRIVATE)
        self.assertEqual(task["target_agent"], "atlas")
        self.answer("atlas", "Okay.")
        self.wrote(self.reply("Quinn, yea do that", TAG))
        self.begin(True)
        self.shown(TAG)
        self.wrote(self.reply("yea do that", TAG, operator="someone else"))
        self.wrote(self.reply("yea do that", TAG), "Alpha tag")

    # ── it has to have been posted ───────────────────────────────────────────
    def test_a_question_that_was_not_posted_cannot_be_answered(self):
        for direct, how, words in itertools.product((True, False), ("waiting", "refused", "gave up", "cut off"), ("yea do that", "Yes, create the Alpha tag.")):
            with self.subTest(how, words=words, direct=direct):
                self.begin(direct)
                line = "Here's what I'd do. " + "The Alpha tag goes on every record we pull. " * 60 if how == "cut off" else "Here's what I'd do."
                row = self.shown(TAG, deliver=False, line=line)
                fail = [None] * 4 if how != "cut off" else ["m-first", None, None, None, None]
                for _ in range({"waiting": 0, "gave up": 2, "cut off": 2}.get(how, 1)):
                    self.change(row, available_at=bus._now(-1))
                    with patch.object(dispatcher, "_post", side_effect=fail):
                        self.assertFalse(dispatcher.deliver(self.row(row)))
                    fail = [None] * 4
                self.assertEqual(self.row(row)["status"], "failed" if how in ("gave up", "cut off") else "ready")
                task = self.say(words, self.room)
                self.complete.side_effect = [response(*self.writes(TAG)), response("Okay.")]
                target = task["target_agent"]
                if target == "quinn":  # The worker runs before the older post clears, so look at the write itself.
                    self.assertEqual(self.handle("quinn")["status"], "ready")
                self.assertEqual(self.sent, [])

    def test_a_preview_they_never_got_is_previewed_again(self):
        for direct, lost in itertools.product((True, False), ("its post failed", "it's from before this version")):
            with self.subTest(lost, direct=direct):
                self.begin(direct)
                if lost == "its post failed":
                    self.change(self.shown(TAG, deliver=False), status="failed", finished_at=bus._now())
                else:
                    self.shown(TAG)
                    for entry in self.entries():
                        del entry["shown"]
                    for key in [k for k in state._mem if k.startswith("approval_question:")]:
                        del state._mem[key]
                target = self.say("Quinn, yea do that", self.room)["target_agent"]
                if not direct and lost == "its post failed":
                    self.assertEqual(target, "atlas")  # Quinn never showed up in his channel, so he answers and can hand it over again.
                    continue
                self.quinn(self.writes(TAG), use("ask_approval"), "That one didn't reach you.")
                self.assertEqual(self.sent, [])
                self.assertEqual(self.last(), "That one didn't reach you.")  # Nothing to say yes to until they see it.
                self.say("Quinn, show me the tag again", self.room)
                self.shown(TAG)
                self.wrote(self.reply("yea do that", TAG), "Alpha tag")

    def test_a_retried_post_counts_once_it_lands(self):
        self.begin()
        row = self.shown(TAG, deliver=False)
        with patch.object(dispatcher, "_post", return_value=None):
            self.assertFalse(dispatcher.deliver(row))
        self.change(row, available_at=bus._now(-1))
        self.assertTrue(dispatcher.deliver(self.row(row)))
        self.assertFalse(dispatcher.deliver(self.row(row)))
        self.wrote(self.reply("yea do that", TAG), "Alpha tag")

    def test_an_older_question_that_lands_late_is_not_the_one_they_answer(self):
        self.begin()
        old = self.shown(TAG)
        self.say("Quinn, preview the Bravo list too", self.room)
        self.shown(BRAVO)
        with bus.transaction(bus.key(old)) as tx:
            jobs.delivered(tx, tx.task(old["id"]))
        self.wrote(self.reply("yea do that", TAG, BRAVO))
        self.assertTrue(self.last().endswith("Create the Bravo list in DataSift?"), self.last())
        self.wrote(self.reply("yea do that", TAG, BRAVO), "Bravo list")

    def test_a_yes_sent_before_they_saw_it_does_not_count_when_it_arrives_late(self):
        for direct in (True, False):
            with self.subTest("held up on the way in", direct=direct):
                self.begin(direct)
                self.post.side_effect = lambda *a, **kw: "500000000000000500"
                self.shown(TAG)
                self.post.side_effect = lambda *a, **kw: "500000000000000600"
                self.wrote(self.reply("yea do that", TAG, uid="500000000000000400"))
                self.wrote(self.reply("yup sounds good", TAG, uid="500000000000000550"))
                self.wrote(self.reply("Go for it.", TAG, uid="500000000000000700"), "Alpha tag")
            for words in ("yea do that", "Yes, create the Alpha tag."):
                with self.subTest("sent while the preview was still posting", words=words, direct=direct):
                    self.begin(direct)
                    self.post.side_effect = lambda *a, **kw: f"m{next(self.posts)}"
                    row = self.shown(TAG, deliver=False)
                    task = self.say(words, self.room)
                    # After a handoff the newer message is answered first and the preview posts after that.
                    self.assertEqual(dispatcher.deliver(row), direct)
                    if task["target_agent"] == "quinn":
                        self.quinn(self.writes(TAG), "Okay.")
                    self.assertEqual(self.sent, [])

    def test_a_preview_that_came_back_different_is_a_different_change(self):
        payload = {"operator_id": "op", "conversation_id": "c", "task_id": "t1"}
        ops = [jobs.record_preview(payload, *TAG, f'{{"ok": true, "result": {{"commit": false, "writes": [{{"path": "/tag/{n}/"}}]}}}}')
               for n in (1, 1, 2)]
        self.assertEqual(ops[0], ops[1])
        self.assertNotEqual(ops[1], ops[2])

    def test_another_answer_posted_after_it_closes_it(self):
        self.begin()
        asked = self.shown(TAG)
        with bus.transaction(bus.key(asked)) as tx:
            late = tx.insert("quinn", "operator_message", {"text": "x", "operator_id": "op", "channel_id": self.channel}, "discord",
                             conversation_id=asked["conversation_id"], slack_channel=self.channel)
            row = tx.task(late["id"])
            row.update(status="ready", available_at=bus._now(), result={"text": "The count is 12. Want the rest?", "reply": "The count is 12."})
            tx.save(row)
        self.assertTrue(dispatcher.deliver(row))
        self.wrote(self.reply("yea do that", TAG))

    def test_a_handoff_after_asking_asks_nothing(self):
        self.begin()
        self.quinn(use(TAG[0], **TAG[1]), use("ask_approval"), use("hand_off", teammate="atlas", request="Check the farm first."), "Atlas has it.")
        self.assertEqual(self.last(), "Atlas has it.")
        self.answer("atlas", "The farm is 32201. Want the ZIP list?")
        task = self.say("Quinn, yea do that", self.room)
        self.assertEqual(task["target_agent"], "quinn")
        self.quinn(self.writes(TAG), "Okay.")
        self.assertEqual(self.sent, [])

    def test_a_spoken_yes_saves_nothing_and_the_question_is_always_written_down(self):
        for words in ("yea do that", "Yes, create the Alpha tag."):
            with self.subTest(words):
                self.begin()
                self.shown(TAG)
                link = rooms.join(f"v{self.channel}", "quinn", self.channel, "op")
                self.wrote(self.reply(words, TAG, link=link))
                self.wrote(self.reply("Go for it.", TAG))  # Typed, but that question was already used up.
                self.assertTrue(self.last().endswith("Create the Alpha tag in DataSift?"), self.last())
                self.wrote(self.reply("yup sounds good", TAG), "Alpha tag")
                # An answer in a call is normally only spoken. One that asks for a yes is posted too.
                for ask, question in (("what is a tag for?", None), ("what is a list for?", {"kind": "confirm", "ops": ["x"], "text": "Create the Alpha tag in DataSift?"})):
                    self.post.reset_mock()
                    self.send(f"Quinn, {ask}", channel=self.channel, room=QUINN, link=link)
                    task = self.claim("quinn")
                    run = runner.RunResult(text="It groups records.", reply="It groups records.", question=question)
                    dispatcher.work.save(task, dispatcher.work.start(task), run)
                    self.assertTrue(dispatcher.deliver(task))
                    self.assertEqual([c.args[1] for c in self.post.call_args_list],
                                     [f"It groups records.\n\n{question['text']}"] if question else [])

    # ── one message, one decision ────────────────────────────────────────────
    def test_a_reply_is_read_once_and_every_write_gets_that_answer(self):
        self.begin()
        self.shown(TAG, LIST, BRAVO)
        with patch.object(jobs, "_read_answer", wraps=jobs._read_answer) as read:
            self.wrote(self.reply("yea do that", TAG, LIST, BRAVO), "Alpha tag", "Alpha list", "Bravo list")
        self.assertEqual(read.call_count, 1)

    def test_nothing_saves_on_the_turn_that_asks(self):
        for direct in (True, False):
            self.begin(direct)
            self.quinn(use(TAG[0], **TAG[1]), use("ask_approval"), lambda: self.writes(TAG), "The operator approved it.")
            self.assertEqual(self.sent, [])

    def test_the_same_message_twice_and_a_worker_that_died_write_once(self):
        for direct in (True, False):
            with self.subTest(direct=direct):
                self.begin(direct)
                self.shown(TAG, BRAVO)
                task, = self.send("yea do that", channel=self.channel, room=self.room, uid=f"same-{direct}")
                self.assertFalse(self.send("yea do that", channel=self.channel, room=self.room, uid=f"same-{direct}"))
                first = self.claim("quinn")
                # The first worker saved one of the two and was lost before it answered.
                started = dispatcher.work.start(first)
                tool, args = TAG
                tools = {t.name: t for t in skills.tools_for(self.agents["quinn"])}
                self.assertEqual(runner._permission(tools[tool], {**args, "commit": True}, started, "yea do that", ""), "")
                runner._run_commit(tools[tool], {**args, "commit": True}, started, agent=self.agents["quinn"])
                self.wrote(self.sent, "Alpha tag")
                self.change(task, status="pending", claimed_by=None, claimed_at=None, available_at=bus._now(-1))
                self.quinn(self.writes(TAG, BRAVO), "Done.")
                self.wrote(self.sent, "Alpha tag", "Bravo list")

    # ── H12: a code is for its own change ────────────────────────────────────
    def test_a_code_approves_its_own_change_and_a_missing_one_holds_the_rest(self):
        plan = (OLD, LIST)
        both = ("Old tag", "Alpha list")
        for direct, (words, expected) in itertools.product((True, False), (
            ("CODE", ("Old tag",)), ("Yes, code CODE.", ("Old tag",)), ("yea do that, code CODE", ("Old tag",)), ("Yes, delete it, code CODE.", ("Old tag",)),
            ("Yes, delete the Old tag, code CODE.", ("Old tag",)), ("Yes, create the Alpha list.", ("Alpha list",)),
            ("Yes, save both, code CODE.", both), ("Yes, save them, code CODE.", both), ("Yes, delete the Old tag and create the Alpha list, code CODE.", both),
            ("yea do that", ()), ("Yes, save both.", ()), ("Yes, delete the Old tag.", ()), ("Yes, delete the Old tag and create the Alpha list.", ()),
            ("Yes, create the Alpha list, code CODE.", ()), ("Yes, create it, code CODE.", ()), ("Yes, code zz99zz.", ()), ("Yes, save all three, code CODE.", ()),
        )):
            with self.subTest(words, direct=direct):
                self.begin(direct)
                self.shown(*plan)
                code = next(e["confirm_code"] for e in self.entries() if e["confirm_code"])
                self.assertTrue(self.last().endswith(
                    f'Delete the Old tag and create the Alpha list in DataSift? Reply "Yes, save both, code {code}."'), self.last())
                self.wrote(self.reply(words.replace("CODE", code), *plan), *expected)
                if words == "yea do that":  # What's missing is asked for, and the full reply still works.
                    self.assertIn(f"code {code}", self.last())
                    self.wrote(self.reply(f"Yes, save both, code {code}.", *plan), *both)

    def test_two_deletes_have_two_codes(self):
        for direct, (words, expected) in itertools.product((True, False), (
            ("Yes, code ONE.", ("Old tag",)), ("Yes, code TWO.", ("Older tag",)), ("Yes, codes ONE and TWO.", ("Old tag", "Older tag")),
            ("Yes, save both, code ONE.", ()), ("Yes, delete the Older tag, code ONE.", ()),
        )):
            with self.subTest(words, direct=direct):
                self.begin(direct)
                self.shown(OLD, OLDER)
                codes = {e["old"]: e["confirm_code"] for e in self.entries()}
                self.assertNotEqual(codes["old"], codes["older"])
                self.wrote(self.reply(words.replace("ONE", codes["old"]).replace("TWO", codes["older"]), OLD, OLDER), *expected)

    def test_the_words_we_post_name_every_change(self):
        def entry(tool, **args):
            return {"tool": tool, "action": args["action"], "op": str(args), "size": 1, "labels": jobs._labels(args), "status": "previewed",
                    "expires_at": 9e12, "titles": jobs._titles(args), **jobs._change(tool, args)}

        tag, renamed = entry("account_tags", action="create", title="Hot Leads", folder="Marketing"), entry("account_tags", action="rename", tag="Warm", new_title="Hot")
        several, off = entry("account_tags", action="ensure", titles=["A1", "B2", "C3"]), entry("sequences", action="turn-off", sequence="Follow Up")
        unnamed = entry("some_new_tool", action="recount")
        for plan, those, text in (
            ([tag], {0}, "Create the Hot Leads tag in the Marketing folder in DataSift?"), ([renamed], {0}, "Rename the tag Warm to Hot in DataSift?"),
            ([several], {0}, "Create the 3 tags A1, B2 and C3 in DataSift?"), ([off, renamed], {0, 1}, "Turn off the Follow Up sequence and rename the tag Warm to Hot in DataSift?"),
            ([off, renamed], {0}, "Turn off just the Follow Up sequence in DataSift?"), ([unnamed], {0}, "Save the change shown above in DataSift?"),
        ):
            with self.subTest(text):
                self.assertEqual(jobs._question(those, plan)["text"], text)

    def test_the_agent_can_only_ask_about_its_own_waiting_previews(self):
        self.begin()
        row = self.quinn(use("ask_approval"), "Nothing to approve yet.")
        self.assertNotIn("question", row["result"])
        self.say("Quinn, preview the tag", self.room)
        row = self.quinn(use(TAG[0], **TAG[1]), use("ask_approval", changes=["made-up"]), "Here it is.")
        self.assertNotIn("question", row["result"])
        self.wrote(self.reply("yea do that", TAG))


if __name__ == "__main__":
    config.MEMORY_BUS = True
    unittest.main()
