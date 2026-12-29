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

from app import bus, chat, config, dispatcher, hello, jobs, quotes, rooms, runner, scheduler, skills, state  # noqa: E402
from app.channels import Room  # noqa: E402
from test_shared_work import PRIVATE, response, use  # noqa: E402

setUpModule = test_handoffs.setUpModule
QUINN = Room("agent", "quinn", ("quinn",))
TAG = ("account_tags", {"action": "create", "title": "Alpha"})
LIST = ("account_lists", {"action": "create", "title": "Alpha"})
BRAVO = ("account_lists", {"action": "create", "title": "Bravo"})
DELTA = ("account_tags", {"action": "create", "title": "Delta"})
OLD = ("account_tags", {"action": "delete", "tag": "Old"})
OLDER = ("account_tags", {"action": "delete", "tag": "Older"})
WROTE = {"Alpha tag": ("POST", "tag", "Alpha"), "Alpha list": ("POST", "list", "Alpha"), "Bravo list": ("POST", "list", "Bravo"),
         "Delta tag": ("POST", "tag", "Delta"), "Old tag": ("DELETE", "tag", "Old"), "Older tag": ("DELETE", "tag", "Older")}
IDS = {"Old": "00000000-0000-4000-8000-000000000021", "Older": "00000000-0000-4000-8000-000000000022"}
ASSENT = ("yea do that", "Yes.", "Go for it.", "yup sounds good", "Yes, save them.")


class ApprovalQuestions(unittest.TestCase):
    setup_replay, row, change, claim, handle, say, answer, analyzed = (
        getattr(test_handoffs.Handoffs, name) for name in (
            "setup_replay", "row", "change", "claim", "handle", "say", "answer", "analyzed"))
    source = "discord"

    def send(self, text, **how):
        return test_handoffs.Handoffs.send(self, text, **{"source": self.source, **how})

    def setUp(self):
        test_handoffs.Handoffs.setUp(self)
        self.sent, self.posts = [], itertools.count(1)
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
        self.post.side_effect = lambda *a, **kw: f"m{next(self.posts)}"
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

    # ── H13: which change a reply is about, and whether they'd seen it ───────
    def at(self, n):
        """A message ID the way the platform numbers them."""
        return str(500000000000000000 + n) if self.source == "discord" else f"1798400000.{n:06d}"

    def numbered(self, *order):
        """Our messages get these places in the channel, in turn."""
        places = iter(order)
        self.post.side_effect = lambda *a, **kw: self.at(next(places))

    def both_platforms(self):
        for source, direct in itertools.product(("discord", "slack"), (True, False)):
            with patch.object(type(self), "source", source), patch.object(config, "CHAT_PLATFORM", source):
                yield source, direct

    def replaced(self, direct, first=TAG, then=DELTA, **kw):
        """The first preview posts at 500. They change their mind, and the new one posts at 700."""
        self.begin(direct)
        self.numbered(500, 700, 900, 1100, 1300, 1500)
        self.shown(first, **kw)
        self.say("Quinn, preview the other one instead", self.room)
        self.shown(then, **kw)

    def test_a_reply_never_reaches_a_change_they_had_not_seen(self):
        for source, direct in self.both_platforms():
            for ask, words, sent in itertools.product(((), None) if source == "discord" else ((),), ("yea do that", "Yes, create the tag.", "Yes, create the Delta tag.", "Yes, create the Alpha tag."), (400, 650)):
                with self.subTest(words, sent=sent, source=source, direct=direct, ask=ask):
                    self.replaced(direct, ask=ask)
                    self.wrote(self.reply(words, TAG, DELTA, uid=self.at(sent)))
                    self.assertTrue(self.last().endswith("Create the Delta tag in DataSift?"), self.last())
                    self.wrote(self.reply("yup sounds good", TAG, DELTA, uid=self.at(1000)), "Delta tag")

    def test_a_late_reply_to_the_first_preview_saves_nothing(self):
        for source, direct in self.both_platforms():
            for ask, words in itertools.product(((), None) if source == "discord" else ((),), ("yea do that", "Yes, create the tag.", "Yes, create the Alpha tag.")):
                with self.subTest(words, source=source, direct=direct, ask=ask):
                    self.begin(direct)
                    self.numbered(500, 700, 900)
                    self.shown(TAG, ask=ask)
                    self.wrote(self.reply(words, TAG, uid=self.at(400)))
                    self.wrote(self.reply("Yes, create the tag.", TAG, uid=self.at(800)), "Alpha tag")  # They've seen it by now.

    def test_replying_to_a_replaced_preview_does_not_approve_the_new_one(self):
        for direct, ask, words in itertools.product((True, False), ((), None), ("yea do that", "Yes, create the tag.", "Yes, create the Delta tag.", "Yes, create the Alpha tag.")):
            with self.subTest(words, direct=direct, ask=ask):
                self.replaced(direct, ask=ask)
                self.wrote(self.reply(words, DELTA, TAG, uid=self.at(800), reply_ref=self.at(500)))
                self.assertTrue(self.last().endswith("Create the Delta tag in DataSift?"), self.last())
                self.wrote(self.reply("Yes, create the tag.", DELTA, uid=self.at(1000), reply_ref=self.at(900)), "Delta tag")
            with self.subTest("the agent only tries the old one", words=words, direct=direct, ask=ask):
                self.replaced(direct, ask=ask)
                self.wrote(self.reply(words, TAG, uid=self.at(800), reply_ref=self.at(500)))
                self.assertTrue(self.last().endswith("Create the Delta tag in DataSift?"), self.last())
        for direct, ref in itertools.product((True, False), (700, None)):
            with self.subTest("on time", direct=direct, ref=ref):
                self.replaced(direct)
                self.wrote(self.reply("Yes, create the tag.", DELTA, TAG, uid=self.at(800), reply_ref=ref and self.at(ref)), "Delta tag")

    def test_a_no_to_an_old_preview_is_not_asked_about_again(self):
        self.replaced(True)
        self.wrote(self.reply("No, leave it alone.", DELTA, TAG, uid=self.at(800), reply_ref=self.at(500)))
        self.assertEqual(self.last(), "Okay.")

    def test_replying_to_a_canceled_preview_or_to_no_preview_saves_nothing(self):
        for direct, words in itertools.product((True, False), ("yea do that", "Yes, create the tag.", "Yes, create the Alpha tag.")):
            with self.subTest("canceled", words=words, direct=direct):
                self.begin(direct)
                self.numbered(500, 700, 900, 1100, 1300, 1500)
                self.shown(TAG)
                self.say("Quinn, cancel all tasks", self.room)
                self.answer("quinn", "Canceled.")
                self.wrote(self.reply(f"Quinn, {words}", TAG, uid=self.at(800), reply_ref=self.at(500)))
                self.say("Quinn, preview the Delta tag", self.room)
                self.shown(DELTA)
                self.wrote(self.reply(words, TAG, DELTA, uid=self.at(1200), reply_ref=self.at(500)))
                self.assertTrue(self.last().endswith("Create the Delta tag in DataSift?"), self.last())
                self.wrote(self.reply("Go for it.", TAG, DELTA, uid=self.at(1400)), "Delta tag")
            with self.subTest("an unrelated answer", words=words, direct=direct):
                self.begin(direct)
                self.numbered(500, 700, 900, 1100)
                self.shown(TAG)
                self.say("Quinn, what is a tag for?", self.room)
                self.quinn("It groups records.")
                self.wrote(self.reply(words, TAG, uid=self.at(800), reply_ref=self.at(700)))
                self.assertTrue(self.last().endswith("Create the Alpha tag in DataSift?"), self.last())
                self.wrote(self.reply("Go for it.", TAG, uid=self.at(1000)), "Alpha tag")

    def test_an_old_question_still_works_while_its_change_is_waiting(self):
        for direct in (True, False):
            with self.subTest(direct=direct):
                self.begin(direct)
                self.numbered(500, 700, 900, 1100, 1300)
                self.shown(TAG, LIST, BRAVO, ask=lambda: {"changes": [self.op("account_tags", "Alpha")]})
                self.say("Quinn, ask me about the Bravo list", self.room)
                self.quinn(lambda: use("ask_approval", changes=[self.op("account_lists", "Bravo")]), "Sure.")
                # Both replies are in before Quinn gets to either. The old one doesn't use up the new question.
                self.send("yea do that", channel=self.channel, room=self.room, uid=self.at(800), reply_ref=self.at(500))
                self.send("yea do that", channel=self.channel, room=self.room, uid=self.at(820))
                self.quinn(self.writes(TAG, LIST, BRAVO), "Okay.")
                self.wrote(self.sent, "Alpha tag")
                self.quinn(self.writes(TAG, LIST, BRAVO), "Okay.")
                self.wrote(self.sent, "Alpha tag", "Bravo list")
            with self.subTest("names something that message didn't show", direct=direct):
                self.begin(direct)
                self.numbered(500, 700, 900, 1100, 1300)
                self.shown(TAG, LIST, BRAVO)
                self.say("Quinn, ask me about the Bravo list", self.room)
                self.quinn(lambda: use("ask_approval", changes=[self.op("account_lists", "Bravo")]), "Sure.")
                self.wrote(self.reply("Yes, create the Alpha tag.", TAG, LIST, BRAVO, uid=self.at(800), reply_ref=self.at(700)))
                self.assertTrue(self.last().endswith("Create just the Alpha tag in DataSift?"), self.last())
                self.wrote(self.reply("yea do that", TAG, LIST, BRAVO, uid=self.at(1000)), "Alpha tag")

    def test_an_old_reply_and_a_good_one_in_the_queue_together(self):
        for direct, words, good_first, delay in itertools.product((True, False), ("yea do that", "Yes, create the tag."), (True, False), (0, 60)):
            for how in ("late", "a reply to the old one"):
                with self.subTest(how, words=words, good_first=good_first, delay=delay, direct=direct):
                    self.replaced(direct)
                    old = {"uid": self.at(650)} if how == "late" else {"uid": self.at(790), "reply_ref": self.at(500)}
                    for message in ({"uid": self.at(800)}, old) if good_first else (old, {"uid": self.at(800)}):
                        self.send(words, channel=self.channel, room=self.room, delay=delay, **message)
                    turns = [r for r in bus._mem_tasks if r["status"] == "pending"]
                    for row in turns:
                        self.change(row, available_at=bus._now(-1))
                    for _ in turns:
                        row = self.quinn(self.writes(TAG, DELTA), "Okay.", deliver=False)
                        dispatcher.deliver(row)  # It can wait for the other one to be answered.
                    for row in turns:
                        if self.row(row)["status"] != "done":
                            self.change(row, available_at=bus._now(-1))
                            self.assertTrue(dispatcher.deliver(self.row(row)))
                    self.wrote(self.sent, "Delta tag")

    def test_two_messages_in_one_turn_both_have_to_qualify(self):
        self.begin()
        self.numbered(500, 700, 900)
        self.shown(TAG, ask=None)
        self.send("yes", channel=self.channel, room=self.room, uid=self.at(400), delay=60)
        task, = self.send("the Alpha tag", channel=self.channel, room=self.room, uid=self.at(600), delay=60)
        self.assertEqual(task["payload"]["text"], "yes\nthe Alpha tag")
        self.change(task, available_at=bus._now(-1))
        self.quinn(self.writes(TAG), "Okay.")
        self.assertEqual(self.sent, [])
        self.wrote(self.reply("yea do that", TAG, uid=self.at(800)), "Alpha tag")

    def test_a_code_does_not_carry_an_old_reply_to_a_new_preview(self):
        for source, direct in self.both_platforms():
            for how in ("late", "a reply to the old one", "on time") if source == "discord" else ("late", "on time"):
                with self.subTest(how, source=source, direct=direct):
                    self.replaced(direct, first=OLD, then=OLD)  # The same delete, previewed twice. Its code is the same.
                    code, = {e["confirm_code"] for e in self.entries()}
                    message = {"late": {"uid": self.at(650)}, "on time": {"uid": self.at(800)},
                               "a reply to the old one": {"uid": self.at(800), "reply_ref": self.at(500)}}[how]
                    self.wrote(self.reply(f"Yes, code {code}.", OLD, **message), *(("Old tag",) if how == "on time" else ()))
                    if how != "on time":
                        self.assertIn(f"code {code}", self.last())
                        self.wrote(self.reply(f"Yes, delete the Old tag, code {code}.", OLD, uid=self.at(1000)), "Old tag")

    def test_any_part_of_a_long_preview_can_be_replied_to(self):
        line = "Here's what I'd do. " + "The Alpha tag goes on every record we pull. " * 60
        for direct, (part, sent, expected) in itertools.product((True, False), ((500, 600, ("Alpha tag",)), (501, 600, ("Alpha tag",)), (None, 501, ("Alpha tag",)), (None, 500, ()))):
            with self.subTest(part=part, sent=sent, direct=direct):
                self.begin(direct)
                self.numbered(500, 502, 700, 900)
                self.shown(TAG, line=line)
                part = {500: 500, 501: 502}.get(part)
                sent = {500: 501, 501: 503}.get(sent, sent)  # 501 is after the first part and before the question.
                self.wrote(self.reply("yea do that", TAG, uid=self.at(sent), reply_ref=part and self.at(part)), *expected)

    # ── H14: the first part of a long message is up before its question is ───
    def split_question(self, direct, during=None):
        """The changes are shown at 500. The question about one of them comes later, in the second part of a long answer."""
        self.begin(direct)
        self.numbered(500, 700, 702, 900, 1100, 1300)
        self.shown(TAG, LIST, OLD, ask=None, line="I can create an Alpha tag and an Alpha list, and delete the Old tag. Which one?")
        self.send("Quinn, explain the tag before I decide.", channel=self.channel, room=self.room, uid=self.at(600))
        self.post.reset_mock()
        if during:
            number = self.post.side_effect
            self.post.side_effect = lambda *a, **kw: during() if len(self.post.call_args_list) == 2 and not self.early else number()
        line = "The Alpha tag goes on every record we pull. "
        self.quinn(lambda: use("ask_approval", changes=[self.op("account_tags", "Alpha")]),
                   "Here's how this works. " + line * (chat.max_message() // len(line) + 5))  # Just too long for one message.
        first, second = (c.args[1] for c in self.post.call_args_list)
        self.assertNotIn("in DataSift?", first)
        self.assertTrue(second.endswith("Create just the Alpha tag in DataSift?"), second)
        self.assertEqual(self.sent, [])

    def test_a_reply_to_the_first_part_sent_before_the_question_saves_nothing(self):
        plan = (TAG, LIST, OLD)
        for direct, words in itertools.product((True, False), (
                "yea do that", "Yes, create the tag.", "Yes, create the Alpha tag.", "Yes, create the Alpha list.", "Yes, delete the Old tag, code {code}.")):
            with self.subTest(words, direct=direct):
                self.split_question(direct)
                code, = {e["confirm_code"] for e in self.entries() if e["confirm_code"]}
                self.wrote(self.reply(words.format(code=code), *plan, uid=self.at(701), reply_ref=self.at(700)))
                self.assertTrue(self.last().endswith("Create just the Alpha tag in DataSift?"), self.last())
                self.wrote(self.reply("yup sounds good", *plan, uid=self.at(1000)), "Alpha tag")

    def test_any_part_can_be_replied_to_once_the_question_is_posted(self):
        for source, direct in self.both_platforms():
            for sent, part, expected in ((701, None, ()), (703, None, ("Alpha tag",)), (703, 700, ("Alpha tag",)), (703, 702, ("Alpha tag",))):
                if source == "slack" and part:
                    continue  # Slack doesn't say which message they replied to.
                with self.subTest(source=source, direct=direct, sent=sent, part=part):
                    self.split_question(direct)
                    self.wrote(self.reply("yea do that", TAG, LIST, OLD, uid=self.at(sent), reply_ref=part and self.at(part)), *expected)

    def test_a_reply_that_reaches_us_between_the_two_parts_saves_nothing(self):
        for direct, words in itertools.product((True, False), ("yea do that", "Yes, create the Alpha tag.")):
            with self.subTest(words, direct=direct):
                self.early = []

                def reply(words=words):
                    self.early += self.send(words, channel=self.channel, room=self.room, uid=self.at(701), reply_ref=self.at(700))
                    return self.at(702)

                self.split_question(direct, during=reply)
                self.assertEqual(len(self.early), 1)
                self.numbered(900, 1100)
                if self.early[0]["target_agent"] == "quinn":
                    self.quinn(self.writes(TAG, LIST), "Okay.")
                else:
                    self.answer("atlas", "Okay.")
                self.assertEqual(self.sent, [])
                self.wrote(self.reply("Quinn, yes, create the Alpha tag.", TAG, LIST, uid=self.at(1000)), "Alpha tag")

    def test_an_early_reply_does_not_use_up_a_good_yes(self):
        for direct, good_first in itertools.product((True, False), (True, False)):
            with self.subTest(good_first=good_first, direct=direct):
                self.split_question(direct)
                early, good = {"uid": self.at(701), "reply_ref": self.at(700)}, {"uid": self.at(703), "reply_ref": self.at(700)}
                for message in (good, early) if good_first else (early, good):
                    self.send("yea do that", channel=self.channel, room=self.room, **message)
                for _ in [r for r in bus._mem_tasks if r["status"] == "pending"]:
                    before = len(self.sent)
                    turn = self.quinn(self.writes(TAG, LIST), "Okay.")
                    on_time = turn["payload"]["first_message_id"] == self.at(703)
                    self.wrote(self.sent[before:], *(("Alpha tag",) if on_time else ()))
                self.wrote(self.sent, "Alpha tag")

    def test_a_preview_they_had_read_can_be_named_while_a_later_question_posts(self):
        for direct in (True, False):
            for how in ({"uid": 701}, {"uid": 701, "reply_ref": 500}):
                with self.subTest(how, direct=direct):
                    self.split_question(direct)
                    self.wrote(self.reply("Yes, create the Alpha list.", TAG, LIST, OLD, **{k: self.at(n) for k, n in how.items()}), "Alpha list")

    def test_only_ids_from_the_same_platform_are_compared(self):
        for first, second, before in (
            ("500000000000000400", "500000000000000500", True), ("500000000000000500", "500000000000000400", False), ("99", "100", True),
            ("1798400000.000400", "1798400000.000500", True), ("1798400001.000100", "1798400000.000500", False),
            ("1798400000.000400", "500000000000000500", False), ("m1", "m2", False), ("", "100", False), (None, "100", False), ("5", "5", False),
        ):
            with self.subTest(first=first, second=second):
                self.assertEqual(jobs.sent_before(first, second), before)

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

    # ── H15: a report to the room comes between the question and the yes ─────
    def report(self, text="9 records need a task. Want me to list them?", *, channel="", ok=True, row=None):
        """The real scheduled task and its real delivery. It belongs to no operator and no conversation."""
        row = row or scheduler.enqueue(self.agents["quinn"], {"skill": "kpi-engine"}, reason="scheduled", channel_id=channel or self.channel)
        self.change(row, status="ready", result={"text": text})
        self.assertEqual(dispatcher.deliver(self.row(row)), ok)
        return self.row(row)

    def test_a_plain_yes_after_a_report_saves_nothing_and_is_asked_again(self):
        for source, direct in self.both_platforms():
            for words in ASSENT[:4]:
                with self.subTest(words, source=source, direct=direct):
                    self.begin(direct)
                    self.numbered(200, 400, 700, 1100, 1300)
                    self.shown(TAG, BRAVO, ask=lambda: {"changes": [self.op("account_tags", "Alpha")]})
                    self.report()
                    self.wrote(self.reply(words, TAG, BRAVO, uid=self.at(600)))
                    self.assertEqual(self.entries("done"), [])
                    self.assertEqual(self.last(), "Okay.\n\nCreate just the Alpha tag in DataSift?")  # The same question, and only that one.
                    self.wrote(self.reply(words, TAG, BRAVO, uid=self.at(1000)), "Alpha tag")
                    self.wrote(self.reply(words, TAG, BRAVO, uid=self.at(1200)))

    def test_what_still_answers_the_question_around_a_report(self):
        for source, direct in self.both_platforms():
            for name, at, words, ref, expected in (
                ("sent before the report, heard after it", 300, "yea do that", None, True),
                ("names the change", 600, "Yes, create the Alpha tag.", None, True),
                ("replies to the question", 600, "yea do that", 200, True),
                ("replies to the report", 600, "yea do that", 400, False),
                ("a no", 600, "No, wait.", None, False), ("a no to the question", 600, "No, wait.", 200, False),
            ):
                if ref and source == "slack":
                    continue
                with self.subTest(name, source=source, direct=direct):
                    self.begin(direct)
                    self.numbered(200, 400, 700)
                    self.shown(TAG)
                    self.report()
                    self.wrote(self.reply(words, TAG, uid=self.at(at), reply_ref=ref and self.at(ref)), *["Alpha tag"] * expected)

    def test_only_a_report_that_was_posted_here_after_the_question_counts(self):
        for source, direct in self.both_platforms():
            for name in ("another room", "never posted", "before the question", "after the yes"):
                with self.subTest(name, source=source, direct=direct):
                    self.begin(direct)
                    if name == "before the question":
                        self.numbered(*([100, 150, 200, 700] if not direct else [150, 200, 700]))
                        self.report()
                        self.numbered(200, 700)
                    else:
                        self.numbered(200, 650 if name == "after the yes" else 400, 700)
                    self.shown(TAG)
                    if name == "never posted":
                        with patch.object(chat, "post_message", return_value=None):
                            self.report(ok=False)
                    elif name == "another room":
                        self.report(channel="999999999999999999")
                    elif name == "after the yes":
                        self.report()
                    self.wrote(self.reply("yea do that", TAG, uid=self.at(600)), "Alpha tag")

    def test_a_report_that_failed_partway_still_came_between(self):
        for source, direct in self.both_platforms():
            with self.subTest(source=source, direct=direct):
                self.begin(direct)
                self.numbered(200, 700)
                self.shown(TAG)
                with patch.object(chat, "post_message", side_effect=[self.at(400), None]):
                    self.report("9 records need a task. Want me to list them? " * 100, ok=False)
                self.wrote(self.reply("yea do that", TAG, uid=self.at(600)))

    def test_a_report_we_hear_about_after_the_yes_is_still_checked_before_the_write(self):
        """The message arrives while the report is going up. The report's place is saved before the write is tried."""
        for source, direct in self.both_platforms():
            for ref, expected in ((None, ()), (200, ("Alpha tag",))):
                if ref and source == "slack":
                    continue
                with self.subTest(ref=ref, source=source, direct=direct):
                    self.begin(direct)
                    self.numbered(200, 400, 700, 1100)
                    self.shown(TAG)
                    task, = self.send("yea do that", channel=self.channel, room=self.room, uid=self.at(600), reply_ref=ref and self.at(ref))
                    self.assertTrue(self.row(task)["payload"].get("answering"))
                    self.report()
                    self.quinn(self.writes(TAG), "Okay.")
                    self.wrote(self.sent, *expected)
                    if not expected:
                        self.assertTrue(self.last().endswith("Create the Alpha tag in DataSift?"), self.last())
                        self.wrote(self.reply("yea do that", TAG, uid=self.at(1000)), "Alpha tag")

    def test_a_question_asked_after_the_report_is_answered(self):
        for source, direct in self.both_platforms():
            with self.subTest(source=source, direct=direct):
                self.begin(direct)
                self.numbered(200, 400, 500, 700)
                self.shown(TAG)
                self.report()
                self.say("Quinn, preview the Delta tag instead", self.room)
                self.shown(DELTA, ask=lambda: {"changes": [self.op("account_tags", "Delta")]})
                self.wrote(self.reply("yea do that", TAG, DELTA, uid=self.at(600)), "Delta tag")

    def test_a_report_in_the_channel_is_not_in_the_thread(self):
        with patch.object(type(self), "source", "slack"), patch.object(config, "CHAT_PLATFORM", "slack"):
            for where in ("channel", "thread"):
                with self.subTest(where), bus.transaction() as tx:
                    row = {"payload": {}, "slack_channel": "C1", "slack_thread": self.at(100) if where == "thread" else None}
                    jobs.posted(tx, row, self.at(400))
                    question, message = {"posts": [self.at(200)]}, {"first_message_id": self.at(600)}
                    seen = {t: jobs._moved_on(question, [message], tx.get(jobs._room_posts("C1", t))) for t in (None, self.at(100))}
                    self.assertEqual(seen, {None: True, self.at(100): where == "thread"})

    def test_the_team_pitch_comes_between_too(self):
        """Not scheduled, but it belongs to no conversation either. On Discord it replies to a message, and that isn't a thread."""
        for _, direct in self.both_platforms():
            self.begin(direct)
            self.numbered(200, 400, 700)
            self.shown(TAG)
            reply_to = self.at(300) if self.source == "discord" else None
            self.report("I map markets. Want to see yours?", row=hello.start_datasift_pitch(self.channel, reply_to, ["quinn"]))
            self.wrote(self.reply("yea do that", TAG, uid=self.at(600)))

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

    def test_a_code_in_a_pasted_quote_deletes_nothing(self):
        for source, direct in self.both_platforms():
            for words, expected in (
                ("> code CODE\nYes, delete the Old tag.", ()), ("> code CODE\nyea do that", ()), ("&gt; code CODE\nyea do that", ()),
                ("yea do that\n>>> code CODE", ()), (">>> The Old tag\ncode CODE", ()), ("```\ncode CODE\n```\nyes", ()),
                ("> Delete the Old tag in DataSift?\nYes, code CODE.", ("Old tag",)), ("> code CODE\nYes, code CODE.", ("Old tag",)),
                ("yes, `CODE`", ("Old tag",)),
            ):
                with self.subTest(words, source=source, direct=direct):
                    self.begin(direct)
                    self.shown(OLD)
                    code, = {e["confirm_code"] for e in self.entries()}
                    self.wrote(self.reply(words.replace("CODE", code), OLD), *expected)
                    if not expected:  # It's still waiting, and typing the code works.
                        self.wrote(self.reply(f"Yes, code {code}.", OLD), "Old tag")

    # ── H16, H17: what they quoted isn't what they said ──────────────────────
    def test_an_example_in_a_quote_approves_nothing(self):
        yes = "Yes, create the Alpha tag."
        for source, direct in self.both_platforms():
            for words in (
                f"```\n{yes}\n```", f"```\n{yes}", f"```{yes}```", f"```text\n{yes}\n```\n", f"please\n```\n{yes}\n```", f"`{yes}`",
                f"> {yes}", f"&gt; {yes}", f">>> Suggested reply\n{yes}", f"&gt;&gt;&gt; Suggested reply\n{yes}", f"> ```\n> {yes}\n> ```",
                "the Alpha tag\n```\nyes\n```", "the Alpha tag\n>>> yes", "create\n> the Alpha tag\n`yes`",
            ):
                with self.subTest(words, source=source, direct=direct):
                    self.begin(direct)
                    self.shown(TAG)
                    self.wrote(self.reply(words, TAG))
                    self.wrote(self.reply(f"Quinn, {yes}", TAG), "Alpha tag")  # It was still waiting for their own yes.

    def test_their_own_yes_beside_a_quote_saves_once(self):
        for source, direct in self.both_platforms():
            for words in (
                "> Create the Alpha tag?\nYea do that.", "&gt; Create the Alpha tag in DataSift?\nYea do that.",
                "> Here's what I'd do.\n> Create the Alpha tag in DataSift?\nyup sounds good", "Yes.\n> Create the Alpha tag in DataSift?",
                "Yea do that.\n>>> Create the Alpha tag in DataSift?", "```\nCreate the Alpha tag\n```\nYes.",
                "> ```\n> Create the Alpha tag\n> ```\nYes.", "```\n>>> the Alpha tag\n```\nGo for it.",
                "> Create the Alpha tag?\nYes, create the `Alpha` tag.", "> Quinn: Create the Alpha tag in DataSift?\nYes, create the Alpha tag.",
            ):
                with self.subTest(words, source=source, direct=direct):
                    self.begin(direct)
                    self.shown(TAG)
                    self.wrote(self.reply(words, TAG), "Alpha tag")
                    self.wrote(self.reply(words, TAG))  # One question, one answer.

    def test_a_quote_adds_nothing_to_what_they_said(self):
        plan = (TAG, LIST, BRAVO)
        for source, direct in self.both_platforms():
            for words, *expected in (
                ("> Yes, save the Bravo list.\nYes, save the Alpha tag.", "Alpha tag"), ("```\nthe Bravo list\n```\nYes, save the Alpha list.", "Alpha list"),
                ("Yes, save the Alpha tag.\n>>> and the Alpha list\nand the Bravo list", "Alpha tag"),
                ("> the Alpha tag\nYes, save Alpha.",), ("Yes, save Alpha.\n```\nthe Alpha tag\n```",),  # Still the tag or the list.
                ("```\nno, wait\n```\nYes, save the Alpha tag.",), ("Yes, save the Alpha tag.\n>>> The Alpha tag\nno, not yet",),  # Maybe theirs.
            ):
                with self.subTest(words, source=source, direct=direct):
                    self.begin(direct)
                    self.shown(*plan)
                    self.wrote(self.reply(words, *plan), *expected)

    def test_a_quote_ends_with_the_message_it_is_in(self):
        for source, direct in self.both_platforms():
            for first, second, *expected in (
                (">>> Create the Alpha tag in DataSift?", "Yea do that.", "Alpha tag"), ("&gt;&gt;&gt; Here's what I'd do.\nCreate the Alpha tag", "Yes.", "Alpha tag"),
                ("```\nCreate the Alpha tag", "Yes.", "Alpha tag"), ("```\nYes, create the Alpha tag.", "thanks"), (">>> Reply\nYes, create the Alpha tag.", "thanks"),
                (">>> Create the Alpha tag\nno, hold off", "Yes."), ("Yes.", "```\nno, hold off"),
            ):
                with self.subTest(first, second=second, source=source, direct=direct):
                    self.begin(direct)
                    self.shown(TAG)
                    for text in (first, second):
                        task, = self.send(text, channel=self.channel, room=self.room, delay=60)
                    self.assertEqual(len(task["payload"]["joined"]), 1)
                    self.change(task, available_at=bus._now(-1))
                    if task["target_agent"] == "quinn":
                        self.quinn(self.writes(TAG), "Okay.")
                    self.wrote(self.sent, *expected)

    def test_a_reply_under_a_quoted_question_goes_where_it_would_without_the_quote(self):
        for words in ("Yea do that.", "No, wait.", "What's a tag for?", "Yes, but name it Delta", "Atlas, yes", "Quinn, yes",
                      "Atlas, what's on our sales board?", "Pull the sales board"):
            for quote in ("", "> Create the Alpha tag in DataSift?\n", "```\nCreate the Alpha tag in DataSift?\n```\n"):
                with self.subTest(words, quote=quote):
                    self.begin(False)
                    self.shown(TAG)
                    task = self.say(quote + words, PRIVATE)
                    if not quote:
                        bare = task
                    self.assertEqual((task["target_agent"], task["payload"]["assignment"]), (bare["target_agent"], bare["payload"]["assignment"]))
        with self.subTest("a request in a quote that isn't about the question"):
            self.begin(False)
            self.shown(TAG)
            self.assertEqual(self.say("> Pull the sales board\nCan you do this one?", PRIVATE)["target_agent"], "atlas")

    def test_quoting_a_question_does_not_bring_it_back(self):
        words = "> Create the Alpha tag in DataSift?\nYea do that."
        for source, direct in self.both_platforms():
            with self.subTest("canceled", source=source, direct=direct):
                self.begin(direct)
                self.shown(TAG)
                self.say("Quinn, cancel all tasks", self.room)
                self.answer("quinn", "Canceled.")
                self.wrote(self.reply(words, TAG))
            with self.subTest("they talked about something else", source=source, direct=direct):
                self.begin(direct)
                self.shown(TAG)
                self.say("Quinn, what is a tag for?", self.room)
                self.quinn("It groups records. Want an example?")
                self.wrote(self.reply(words, TAG))
            with self.subTest("a newer question", source=source, direct=direct):
                self.replaced(direct)
                self.wrote(self.reply("> Create the Alpha tag in DataSift?\nYes, create the Alpha tag.", TAG, DELTA, uid=self.at(800)))

    # ── H18: a quote of another question can't move a yes to this one ─────────
    def test_a_yes_under_a_replaced_question_asks_about_the_new_one(self):
        old = "Create the Alpha tag in DataSift?"
        for source, direct in self.both_platforms():
            for words in (
                f"> {old}\nYea do that.", f"&gt; {old}\nYea do that.", f"```\n{old}\n```\nYes.", f"Go for it.\n> {old}", f"Yes.\n>>> {old}",
                f"> Here's what I'd do.\n> {old}\nyup sounds good", f"> *{old}*\nYes, save it.", "> Alpha\nYes, save that one.",
                f"> {old}\n> Create the Delta tag in DataSift?\nYes.", f"> Quinn: {old}\nYes, create the tag.", "> Create the Delta list in DataSift?\nYea do that.",
                "> Here's what I'd do.\nYea do that.",  # Both messages said it.
                "> Delete it?\nYes.",
            ):
                with self.subTest(words, source=source, direct=direct):
                    self.replaced(direct)
                    self.wrote(self.reply(words, DELTA, TAG, uid=self.at(800)))
                    self.assertTrue(self.last().endswith("Create the Delta tag in DataSift?"), self.last())
                    self.assertEqual([e["new"] for e in self.entries()], ["delta"])
                    self.wrote(self.reply("Yea do that.", DELTA, TAG, uid=self.at(1000)), "Delta tag")
                    self.wrote(self.reply("Yea do that.", DELTA, TAG, uid=self.at(1200)))

    def test_a_yes_under_the_current_question_still_saves_once(self):
        for source, direct in self.both_platforms():
            for words in ("> Create the Delta tag in DataSift?\nYea do that.", "&gt; Create the Delta tag in DataSift?\nYes.", "```\nCreate the Delta tag in DataSift?\n```\nYes.",
                          "> Here's what I'd do.\n> Create the Delta tag in DataSift?\nGo for it.", "> Create the Alpha tag in DataSift?\nYes, create the Delta tag.",
                          "Yea do that.", "> Create it?\nYes."):
                with self.subTest(words, source=source, direct=direct):
                    self.replaced(direct)
                    self.wrote(self.reply(words, DELTA, TAG, uid=self.at(800)), "Delta tag")
                    self.wrote(self.reply(words, DELTA, TAG, uid=self.at(1000)))

    def test_the_same_name_on_something_else_is_another_question(self):
        """The name fits both, so only words that couldn't mean the quoted one pick the new one."""
        gone, back = ("account_tags", {"action": "delete", "tag": "Old"}), ("account_lists", {"action": "create", "title": "Old"})
        for source, direct in self.both_platforms():
            for first, then, quoted, words, *expected in (
                (TAG, LIST, "Create the Alpha tag in DataSift?", "Yea do that."), (TAG, LIST, "Create the Alpha tag in DataSift?", "Yes, create Alpha."),
                (TAG, LIST, "Alpha", "Yes."), (TAG, LIST, "Create the Alpha tag in DataSift?", "Yes, create the Alpha list.", "Alpha list"),
                (TAG, LIST, "Create the Alpha list in DataSift?", "Yes.", "Alpha list"),
                (gone, back, "Delete the Old tag in DataSift?", "Yes."), (gone, back, "Delete the Old tag in DataSift?", "Yes, save Old."),
            ):
                with self.subTest(quoted, words=words, source=source, direct=direct):
                    self.replaced(direct, first, then)
                    self.wrote(self.reply(f"> {quoted}\n{words}", then, first, uid=self.at(800)), *expected)
                    if not expected:
                        self.assertIn(f"Create the {then[1]['title']} list in DataSift?", self.last())

    def test_quoting_part_of_a_question_does_not_approve_the_rest(self):
        for source, direct in self.both_platforms():
            for words, *expected in (("> Create the Alpha tag\nYea do that.",), ("> the Bravo list in DataSift?\nYes, save them.",),
                                     ("> Create the Alpha tag\nYes, save both.",), ("> Create the Alpha tag and the Bravo list in DataSift?\nYes.", "Alpha tag", "Bravo list"),
                                     ("> Create the Alpha tag\nYes, create the Alpha tag.", "Alpha tag")):
                with self.subTest(words, source=source, direct=direct):
                    self.begin(direct)
                    self.shown(TAG, BRAVO)
                    text = self.last().rsplit("\n", 1)[-1]
                    words = words.replace("Create the Alpha tag and the Bravo list in DataSift?", text)
                    self.wrote(self.reply(words, TAG, BRAVO), *expected)

    def test_asking_the_same_thing_again_is_the_same_question(self):
        for source, direct in self.both_platforms():
            with self.subTest(source=source, direct=direct):
                self.replaced(direct, TAG, TAG)
                self.wrote(self.reply("> Create the Alpha tag in DataSift?\nYea do that.", TAG, uid=self.at(800)), "Alpha tag")

    def test_replying_to_the_question_settles_words_both_said(self):
        for quote, *expected in (("Here's what I'd do.", "Delta tag"), ("Create the Alpha tag in DataSift?",)):
            with self.subTest(quote):
                self.replaced(True)
                self.wrote(self.reply(f"> {quote}\nYea do that.", DELTA, TAG, uid=self.at(800), reply_ref=self.at(700)), *expected)

    def test_the_right_question_is_asked_even_when_the_agent_tries_nothing(self):
        for source, direct in self.both_platforms():
            for words, asks in (("> Create the Alpha tag in DataSift?\nYea do that.", True), ("> Create the Alpha tag in DataSift?\nWhat's a tag for?", False),
                                ("> Create the Alpha tag in DataSift?\nNo, hold off.", False)):
                with self.subTest(words, source=source, direct=direct):
                    self.replaced(direct)
                    self.send(words, channel=self.channel, room=self.room, uid=self.at(800))
                    self.quinn("Okay.")
                    self.assertEqual(self.sent, [])
                    self.assertEqual(self.last().endswith("Create the Delta tag in DataSift?"), asks, self.last())

    def test_what_counts_as_their_own_words(self):
        for text, own in (
            ("yes", "yes"), ("a\n> b\nc", "a\nc"), ("&gt; b\nc", "c"), (" > b\nc", "c"), ("a\n>>> b\nc", "a"), ("a ```b``` c", "a   c"),
            ("a\n```\nb\n```\nc", "a\nc"), ("a\n```\nb", "a"), ("```\n>>> b\n```\nc", "c"), ("> ```\n> b\n> ```\nc", "c"),
            ("> ```\nb", ""), ("> ```\n```b```", ""), ("> ```\n```\nb\n```\nc", ""), ("> ```\n```\n> ```\n```b```", ""), ("say `b`", "say `b`"), ("5 > 3", "5 > 3"), ("", ""), (None, ""),
        ):
            with self.subTest(text):
                self.assertEqual(quotes.own_words(text), own)
                self.assertEqual(quotes.own_words(quotes.closed(text or "") + "\nyes").splitlines()[-1:], ["yes"])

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
