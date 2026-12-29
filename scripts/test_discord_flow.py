"""Simulated gateway, floor control and playback; no Discord, ElevenLabs or model connections."""
from __future__ import annotations

import asyncio
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
with patch("dotenv.load_dotenv", return_value=False):
    from app import bus, config, discord_audio as audio, discord_gateway as gateway, rooms, runner, state, voice
    from app.registry import load_agents
import starter_team  # noqa: E402

CHANNEL = "123456789012345678"
FRAME = b"\x10\x20" * (audio.FRAME // 2)
USER = SimpleNamespace(id=123, bot=False)


def message(text, uid=123, *, mentions=(), channel="general"):
    return SimpleNamespace(content=text, id=uid, author=USER, mentions=mentions, reference=None,
                           webhook_id=None, guild=object(), channel=SimpleNamespace(name=channel, id=int(CHANNEL)))


def queue(link, text, *, receipt=False, priority=bus.LIVE):
    scope = f"discord:{CHANNEL}:-:123"
    with bus.transaction(scope) as tx:
        task = tx.insert(link["agent"], "operator_message", {"operator_id": "123", "voice": link, "text": "Question"},
                         "voice", conversation_id=scope, slack_channel=CHANNEL, priority=priority)
        task["result"] = {"text": text, "reply": text}
        rooms.enqueue(tx, task, text, receipt=receipt)
        if not receipt:
            bus.finish(tx, task)
        return task


def setUpModule():
    starter_team.use()


class DiscordFlow(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(config, MEMORY_BUS=True, DATABASE_URL="", CHAT_DEBOUNCE_SECONDS=0))
        self.enterContext(patch.multiple(bus, _mem_tasks=[], _mem_events=[]))
        self.enterContext(patch.object(state, "_mem", {}))
        self.enterContext(patch("httpx.Client.send", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("httpx.AsyncClient.send", side_effect=AssertionError("unexpected network")))
        self.atlas = rooms.join("v", "atlas", CHANNEL, "123")
        self.roma = rooms.join("v", "roma", CHANNEL, "123")
        self.fragments = {}

    def say(self, text, uid="1", operator="123"):
        gateway._voice_turn(self.atlas, operator, uid, text, self.fragments)

    def test_every_bot_can_hear_text_but_only_one_route_or_invite_is_admitted(self):
        state.put("discord:bot:456", {"name": "roma"})
        roma = SimpleNamespace(bot=True, id=456)
        for text, expected, members, channel in (
            ("Hey join me in voice", {"atlas"}, (), "atlas"),
            ("No join me in the voice channel", {"atlas"}, (), "atlas"),
            ("<@!456>, join me on voice", {"roma"}, (roma,), "general"),
            ("Hey <@456>, could you hop into my VC?", {"roma"}, (roma,), "general"),
            ("Atlas & <@456>, jump on the call with me.", {"atlas", "roma"}, (roma,), "general"),
            ("Can you come join us in voice, Quinn?", {"quinn"}, (), "general"),
            ("Atlas and Roma, can you both hop on voice?", {"atlas", "roma"}, (), "general"),
            ("Y'all come join me in voice!", set(config.DISCORD_AGENTS), (), "general"),
            ("Can all of you jump into the voice chat?", set(config.DISCORD_AGENTS), (), "general"),
            ("Can the whole team join us on voice?", set(config.DISCORD_AGENTS), (), "general"),
            ("All right, hop into my VC", {"atlas"}, (), "general"),
            ("Everyone, join me on voice", set(config.DISCORD_AGENTS), (), "general"),
            ("Atlas and Roma, leave voice", {"atlas", "roma"}, (), "general"),
            ("Roma, join me on voice", set(), (), "atlas"),
            ("Hey Diggs, hop in VC", set(), (), "atlas"),
            ("Everyone, hop in VC", {"reed"}, (), "reed"),
            ("Join my voice chat", set(), (), "unmapped"),
            ("join me on voice", {"atlas"}, (), "general"),
        ):
            event = message(text, text, mentions=members, channel=channel)
            with self.subTest(text=text):
                command = "leave" if "leave" in text else "join"
                self.assertEqual({name for name in config.DISCORD_AGENTS if gateway._intake(name, event) == command}, expected)
                self.assertFalse(any(gateway._intake(name, event) for name in config.DISCORD_AGENTS))
                self.assertFalse(bus.due(bus.OPEN))
        self.assertFalse(voice.is_join("Don't join me on voice"))
        self.assertFalse(voice.is_join("How do I get Roma to join me on voice?"))
        event = message("Atlas, have <@456> run comps on 17 Sample Shore.", mentions=(roma,))
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda name: gateway._intake(name, event), config.DISCORD_AGENTS))
        task, = bus.due(("pending",))
        self.assertEqual(task["target_agent"], "atlas")
        self.assertEqual(task["payload"]["operator_id"], "123")
        self.assertNotIn("<@456>", task["payload"]["text"])

    def test_natural_invitations_are_standalone_requests_to_join_now(self):
        for text in (
            "Join voice", "JOIN ME IN VC!", "Join us on Discord voice", "Join the voice channel",
            "No, join me in the voice channel please.", "No I meant join me on voice",
            "Hey Atlas can you please join the voice channel I'm in?", "Come join me in voice chat",
            "Would you mind joining me on voice?", "Come into the voice room", "Hop on voice with us",
            "Can you jump in the VC real quick?", "Get in my voice channel", "Pop into voice please",
            "Jump into Discord voice chat", "Connect to my voice channel", "Join the call",
            "Can you hop on a call with me?", "Meet me in voice", "Let’s switch to voice",
            "Let's talk on voice", "I’m in voice, come join me", "Rejoin my voice chat",
            "I need you to join me on voice right now", "Hey, can you get back on voice?",
            "Can we hop on voice chat?", "Hey, could we talk in voice?", "Come hop in VC",
            "Can you join me over in voice?", "Join me in voice on Discord", "Join my current voice channel",
            "I'm in the VC, could you join me?", "Do you mind joining us on voice?",
            "Can I get you to join me in Discord voice?", "Can you talk with me on voice?",
            "enter vocie chat", "ok im in voice channel, join me", "Atlas, im in the VC join me",
        ):
            with self.subTest(invitation=text):
                self.assertTrue(voice.is_join(text))
                self.assertFalse(voice.is_leave(text))
        for text in (
            "No, don't join me in voice", "Atlas, please do NOT jump on the call",
            "Do not join my voice channel", "No need to hop into VC", "No one join voice",
            "Don't let everyone join me on voice", "Never join voice", "Can you not join me on voice?",
            "What happens if I ask you to join me in voice?", "Can anyone join the voice channel?",
            "Atlas said join me in voice", "He wants you to join the call", "I joined the voice channel",
            "The seller asked me to hop on a call", "Join my list", "Join these records in DataSift",
            "Join me later", "Hop into voice after the report", "Join me on voice tomorrow",
            "When I say join me on voice, what happens?", "If I join VC", "Are you in voice?",
            "Join me in text chat", "Leave a voice message", "Get me the call recording",
            "Call me", "Join the call with the seller", "How do I get Roma to join me on voice?",
            '"join me on voice"', "‘join me in voice’", "`join me on voice`", "> join me on voice",
            "~~join voice~~", "||join voice||", "We talk on voice", "Can we not talk in voice?",
            "join voice and pull comps", "Hey Google, join me on voice", "leave voice",
            "dont join me in vocie", "im in voice", "He said im in voice, join me",
        ):
            with self.subTest(not_invited=text):
                self.assertFalse(voice.is_join(text))
        self.assertIsNone(voice.command("How do I join two lists using voice commands?"))

    async def test_voice_help_answers_once_without_opening_the_mic_or_asking_the_model(self):
        for text in (
            "How do I get you to join me in voice?", "Atlas, do you support voice chat?", "Voice commands?",
            "How do I invite you?", "How can I get you into voice?", "Everyone, what are your voice commands?",
            "Are you able to join me on voice?", "Can you speak in voice?", "How does voice work?",
            "How do I get Roma to join me on voice?", "Can you join me?",
        ):
            event = message(text, text)
            event.channel.send = AsyncMock()
            with self.subTest(text=text), patch.object(voice, "voice_ready", return_value=True):
                for agent in config.DISCORD_AGENTS:
                    bot = SimpleNamespace(agent_name=agent, enter_voice=AsyncMock(), leave_voice=AsyncMock(), _move=asyncio.Lock())
                    await gateway.AgentBot.on_message(bot, event)
                    bot.enter_voice.assert_not_awaited()
                    bot.leave_voice.assert_not_awaited()
                event.channel.send.assert_awaited_once()
                reply = event.channel.send.await_args.args[0]
                name = "Roma" if "Roma" in text else "Atlas"
                self.assertIn(f"{name}, join me in voice", reply)
                self.assertIn(f"{name}, leave voice", reply)
                self.assertFalse(bus.due(bus.OPEN))

    def test_copy_controls_are_explicit_and_separate_from_stopping_speech(self):
        for action, examples in (
            ("on", ("Chat copies on", "Atlas, turn on chat copies.", "Enable Discord chat messages for this call",
                    "Can you post your replies in chat too?", "Turn the transcript on", "Can we enable chat copies?")),
            ("off", ("Chat copies off", "Voice only, please", "Hey Roma, stop posting in chat",
                     "Don't send me Discord messages", "Disable chat copies for this session", "Keep it voice only.",
                     "Stop messaging me on Discord", "Can you stop sending me messages in chat?")),
            ("status", ("Chat copies status", "Are chat copies on?", "Is the transcript on?")),
            (None, ("Don't turn on chat copies", "How do I turn on chat copies?", "Send a text to the seller",
                    "Post this on the message board", "Stop talking", "Join me in voice", "Leave voice",
                    "He said chat copies on", "`chat copies on`", "Chat copies off and run comps")),
        ):
            for text in examples:
                with self.subTest(text=text):
                    self.assertEqual(voice.copy_command(text), action)

    async def test_text_copy_switch_requires_the_inviting_thread_and_answers_once(self):
        async def control(text, uid, channel=CHANNEL, operator=123, connected=True):
            event = message(text, uid)
            event.channel.id = int(channel)
            event.channel.send = AsyncMock()
            current = SimpleNamespace(channel=SimpleNamespace(id="v")) if connected else None
            event.author = SimpleNamespace(id=operator, bot=False, voice=current)
            for name in config.DISCORD_AGENTS:
                await gateway.AgentBot.on_message(SimpleNamespace(agent_name=name), event)
            event.channel.send.assert_awaited_once()
            self.assertFalse(bus.due(bus.OPEN))
            return event.channel.send.await_args.args[0].lower()

        self.assertIn("are off", await control("chat copies status", 10))
        self.assertIn("are on", await control("Everyone, chat copies on", 11))
        self.assertIn("no active", await control("chat copies off", 12, channel="99"))
        self.assertIn("no active", await control("chat copies off", 13, operator=999))
        self.assertIn("no active", await control("chat copies off", 14, connected=False))
        self.assertIn("are on", await control("Are chat copies on?", 15))
        self.assertIn("are off", await control("Atlas, voice only", 16))
        self.assertIsNone(rooms.beat(self.atlas)["playing"])

    def test_spoken_copy_controls_confirm_out_loud_without_a_model_or_cutting_a_report(self):
        queue(self.atlas, "There are nine sales.")
        answer = rooms.beat(self.atlas)["playing"]
        self.say("Atlas, turn on chat copies", "on")
        self.assertIn("are on", rooms.chat_copies("v", "123", CHANNEL, "status"))
        self.assertNotIn("cut", rooms.beat(self.atlas)["playing"])
        rooms.played(self.atlas, answer, answer["text"])
        notice = rooms.beat(self.atlas)["playing"]
        self.assertIn("on", notice["text"].lower())
        rooms.played(self.atlas, notice, notice["text"])
        self.say("Roma, stop posting in chat", "off")
        self.assertIn("are off", rooms.chat_copies("v", "123", CHANNEL, "status"))
        notice = rooms.beat(self.roma)["playing"]
        self.assertIn("off", notice["text"].lower())
        rooms.played(self.roma, notice, notice["text"])
        self.assertFalse(bus.due(bus.OPEN))
        self.assertEqual(len(bus.memory_snapshot()["tasks"]), 1)

    def test_latest_control_wins_and_does_not_replace_a_pending_answer(self):
        queue(self.atlas, "Nine sales.", priority=bus.REPORT)
        self.say("Chat copies on")
        self.say("Voice only")
        self.say("Are chat copies on?")
        notice = rooms.beat(self.atlas)["playing"]
        self.assertIn("are off", notice["text"])
        rooms.played(self.atlas, notice, notice["text"])
        self.say(notice["text"])  # An echoed confirmation isn't a new question.
        self.assertEqual(rooms.beat(self.atlas)["playing"]["text"], "Nine sales.")
        self.assertFalse(bus.due(bus.OPEN))

    async def test_leaving_or_moving_resets_only_the_departing_person(self):
        channel = SimpleNamespace(id="v")
        bot = SimpleNamespace(call=SimpleNamespace(channel=channel, link=self.atlas))
        before = SimpleNamespace(channel=channel)
        self.say("Chat copies on")
        rooms.chat_copies("v", "456", "v", "on")
        await gateway.AgentBot.on_voice_state_update(bot, USER, before, before)  # mute, not a move
        self.assertIn("are on", rooms.chat_copies("v", "123", CHANNEL, "status"))
        await gateway.AgentBot.on_voice_state_update(bot, USER, before, SimpleNamespace(channel=None))
        self.assertIn("are off", rooms.chat_copies("v", "123", CHANNEL, "status"))
        self.assertIn("are on", rooms.chat_copies("v", "456", "v", "status"))
        self.assertIsNone(rooms.beat(self.atlas)["playing"])
        self.assertFalse(rooms.beat(self.roma).get("expired"))

    def test_last_matching_invitation_resets_copies_even_with_another_thread_in_the_room(self):
        rooms.join("v", "diggs", "other-thread", "123")
        rooms.chat_copies("v", "123", CHANNEL, "on")
        rooms.leave(self.atlas)
        self.assertIn("are on", rooms.chat_copies("v", "123", CHANNEL, "status"))
        rooms.leave(self.roma)
        self.assertIsNone(rooms.chat_copies("v", "123", CHANNEL, "status"))
        rooms.join("v", "atlas", CHANNEL, "123")
        self.assertIn("are off", rooms.chat_copies("v", "123", CHANNEL, "status"))
        rooms.chat_copies("v", "123", CHANNEL, "on")
        replacement = rooms.join("v", "atlas", CHANNEL, "123")
        self.assertIn("are off", rooms.chat_copies("v", "123", CHANNEL, "status"))
        rooms.chat_copies("v", "123", CHANNEL, "on")
        with patch("app.rooms.time.time", return_value=time.time() + rooms.LEASE + 1):
            self.assertTrue(rooms.beat(replacement)["expired"])
            rooms.join("v", "atlas", CHANNEL, "123")
            self.assertIn("are off", rooms.chat_copies("v", "123", CHANNEL, "status"))

    async def test_invite_needs_a_voice_room_and_a_configured_voice(self):
        bot = gateway.AgentBot("atlas", intents=gateway.discord.Intents.none())
        self.addAsyncCleanup(bot.close)
        for ready, channel, hint in ((True, None, "Join a Discord voice channel"), (False, SimpleNamespace(id=55), "voice ID")):
            event = message("Hey join me in voice", str(ready), channel="atlas")
            event.author = SimpleNamespace(id=123, bot=False, voice=SimpleNamespace(channel=channel))
            event.channel.send = AsyncMock()
            with patch.object(voice, "voice_ready", return_value=ready), patch.object(audio, "connect") as connect:
                await bot.on_message(event)
                connect.assert_not_awaited()
                event.channel.send.assert_awaited_once()
                self.assertIn(hint, event.channel.send.await_args.args[0])
                self.assertIsNone(bot.call)
                self.assertFalse(bus.due(bus.OPEN))

    async def test_rephrased_invite_keeps_the_same_live_session_until_a_move_or_leave(self):
        bot = gateway.AgentBot("atlas", intents=gateway.discord.Intents.none())
        self.addAsyncCleanup(bot.close)
        first, second = SimpleNamespace(id=55), SimpleNamespace(id=66)
        connections = [Mock(channel=c, disconnect=AsyncMock()) for c in (first, second)]
        event = message("Hey join me in voice", 1, channel="atlas")
        event.author = SimpleNamespace(id=123, bot=False, voice=SimpleNamespace(channel=first))
        event.channel.send = AsyncMock()
        with patch.object(voice, "voice_ready", return_value=True), \
                patch.object(audio, "connect", side_effect=connections) as connect, \
                patch.object(audio.Call, "run", side_effect=asyncio.Event().wait):
            await bot.on_message(event)
            original = bot.call
            self.assertIsNotNone(original)
            event.id, event.content = 2, "No join me in the voice channel"
            await bot.on_message(event)
            self.assertIs(bot.call, original)
            connect.assert_awaited_once_with(first)
            connections[0].disconnect.assert_not_awaited()
            self.assertIn("already", event.channel.send.await_args.args[0])

            event.id, event.author.voice.channel = 3, second
            await bot.on_message(event)
            connections[0].disconnect.assert_awaited_once()
            self.assertNotEqual(bot.call.link["session"], original.link["session"])
            self.assertIs(bot.call.channel, second)
            event.id, event.content = 4, "Atlas, leave voice"
            await bot.on_message(event)
            connections[1].disconnect.assert_awaited_once()
            self.assertIsNone(bot.call)
            self.assertFalse(bus.due(bus.OPEN))

    def test_listener_expiry_rejects_late_words_and_does_not_drop_other_speaker(self):
        now = time.time()
        self.assertTrue(rooms.speech_start(self.atlas, "123", "stalled"))
        with patch("app.rooms.time.time", return_value=now + 4):
            self.assertFalse(rooms.beat(self.roma)["listener"])
        with patch("app.rooms.time.time", return_value=now + rooms.LEASE + 0.1):
            status = rooms.beat(self.roma)
            self.assertTrue(status["listener"])
            self.assertFalse(status["pause"])
            self.assertTrue(rooms.beat(self.atlas)["expired"])
            self.say("Look up the property")
            self.assertFalse(bus.due(bus.OPEN))
            gateway._voice_turn(self.roma, "123", "won", "Look up the property", self.fragments)
            task, = bus.due(("pending",))
            self.assertEqual(task["target_agent"], "roma")

    def test_finished_thought_wait_echo_switch_speaker_and_no_cross_operator_context(self):
        queue(self.atlas, "I found nine investor sales.")
        item = rooms.beat(self.atlas)["playing"]
        for text in ("Hey Google, open Loom.", "How do I record with Loom?", "Can Loom record my screen?",
                     "Uh, hey Google, show me the property.", "uh", "I found nine investor sales."):
            self.say(text, text)
        self.assertFalse(bus.due(bus.OPEN))
        self.assertTrue(gateway._worth_saying("Atlas, which SiftMap filters should I show in the Loom?"))
        self.assertNotIn("cut", rooms.beat(self.atlas)["playing"])
        self.say("Wait, what date range are you using?", "date")
        self.say("How far back are you looking?", "date-repeat")
        self.assertTrue(rooms.beat(self.atlas)["playing"]["cut"])
        rooms.played(self.atlas, item, "", item["text"])
        self.say("Roma, look at the", "fragment")
        self.say("Which county?", "separate", "456")
        self.say("property record.", "complete")
        self.say("What is the current status?", "status")
        rows = bus.due(("pending",))
        self.assertEqual([t["target_agent"] for t in rows], ["atlas", "atlas", "roma", "roma"])
        self.assertEqual(rows[0]["payload"]["text"], "what date range are you using?")
        self.assertEqual(rows[1]["slack_channel"], "v")
        self.assertEqual(rows[2]["slack_channel"], CHANNEL)
        self.assertEqual(rows[2]["payload"]["text"], "Roma, look at the property record.")
        self.assertNotEqual(rows[1]["conversation_id"], rows[2]["conversation_id"])

    def test_named_stop_only_cuts_that_agent_and_master_stop_preserves_work(self):
        queue(self.roma, "Roma has the floor.")
        queue(self.atlas, "Here is the report.")
        self.assertIsNone(rooms.beat(self.atlas)["playing"])
        playing = rooms.beat(self.roma)["playing"]
        self.assertIsNone(rooms.beat(self.atlas)["playing"])
        self.say("Atlas, stop talking.", "cut-one")
        self.assertNotIn("cut", rooms.beat(self.roma)["playing"])
        task = bus.enqueue("atlas", "skill_job", {"text": "open work"}, "agent:atlas")
        self.say("Everyone stop.", "cut-all")
        self.assertTrue(rooms.beat(self.roma)["playing"]["cut"])
        rooms.played(self.roma, playing, "Roma has the floor.")
        self.assertIsNone(rooms.beat(self.atlas)["playing"])
        self.assertEqual([t["id"] for t in bus.due(bus.OPEN)], [task["id"]])

    def test_voice_receipt_plays_before_the_assignment_line(self):
        scope = f"discord:{CHANNEL}:-:123"
        with bus.transaction(scope) as tx:
            task = tx.insert("atlas", "operator_message",
                             {"operator_id": "123", "voice": self.atlas, "text": "Rank Duval."},
                             "voice", conversation_id=scope, slack_channel=CHANNEL)
            rooms.enqueue(tx, task, "Got it.", receipt=True)
            rooms.enqueue(tx, task, "I'll rank Duval sold zips. If that's not right, say so.", brief=True)
        first = rooms.beat(self.atlas)["playing"]
        self.assertEqual(first["text"], "Got it.")
        rooms.played(self.atlas, first, first["text"])
        second = rooms.beat(self.atlas)["playing"]
        self.assertEqual(second["text"], "I'll rank Duval sold zips. If that's not right, say so.")

    def test_floor_blocks_speech_and_receipt_loses_to_ready_answer(self):
        self.assertTrue(rooms.speech_start(self.atlas, "123", "mic"))
        task = queue(self.roma, "I heard you.", receipt=True)
        self.assertTrue(rooms.beat(self.roma)["pause"])
        self.assertIsNone(rooms.beat(self.roma)["playing"])
        with bus.transaction(task["conversation_id"]) as tx:
            row = tx.task(task["id"])
            row["status"] = "ready"
            tx.save(row)
        rooms.speech_end(self.atlas, "mic")
        self.assertIsNone(rooms.beat(self.roma)["playing"])

    def test_playback_pauses_without_consuming_and_fences_a_stalled_or_moved_client(self):
        player = audio.Playback({"text": "One sentence. Another sentence.", "agent": "atlas"})
        with patch.object(voice, "stream_frames", side_effect=[[FRAME], [FRAME, FRAME]]):
            player.produce()
        self.assertEqual(player.read(), FRAME)
        player.paused.set()
        self.assertEqual(player.read(), bytes(audio.FRAME))
        player.paused.clear()
        self.assertEqual(player.read(), FRAME)
        self.assertEqual(player.transcript(), ("One sentence.", "Another sentence."))
        player.expires = time.monotonic() - 0.1
        self.assertEqual(player.read(), b"")
        self.assertTrue(player.cancelled.is_set())
        moved = audio.Playback(player.item, in_room=lambda: False)
        moved.frames.put_nowait(FRAME)
        self.assertEqual(moved.read(), b"")

    def _playing(self, listener, speaker):
        """Loop back the frames Discord actually pulled, never queued or paused frames."""
        channel = SimpleNamespace(id=listener["room"])
        link = audio.Call(channel, Mock(), listener, Mock())
        mouth = audio.Call(channel, Mock(), speaker, Mock())
        link.sink = audio.Sink(allowed_users={"123"})
        mouth.player = audio.Playback({"agent": speaker["agent"], "session": speaker["session"],
                                       "text": "Synthetic test."})
        self.addCleanup(mouth.reference.expire, speaker["session"])
        return link, mouth

    def test_low_mic_is_heard_and_steady_noise_stays_below_default(self):
        from app import ear
        mic = ear.Ear()
        for n in [250] * 30:
            mic.push(n.to_bytes(2, "little") * (audio.FRAME // 2))
        self.assertFalse(mic.mid_sentence())
        # A separate speaker has their own noise floor.
        quiet = ear.Ear()
        for n in [290, 310, 350, 310, 305, 285, 320, 295, 310, 300] * 3:
            quiet.push(n.to_bytes(2, "little") * (audio.FRAME // 2))
        self.assertIsNotNone(quiet.push(bytes(audio.FRAME * 60)))

    def test_only_recent_played_audio_in_this_room_is_filtered(self):
        import audioop
        import random

        link, mouth = self._playing(self.atlas, self.roma)
        other = audio.Call(Mock(), Mock(), {**self.atlas, "room": "different"}, Mock())
        rng = random.Random(111)
        outgoing = audioop.mul(rng.randbytes(audio.FRAME), 2, .2)
        mic = audioop.mul(outgoing, 2, .12)
        mouth.player.frames.put_nowait(outgoing)
        mouth.player.paused.set()
        self.assertEqual(mouth.player.read(), bytes(audio.FRAME))
        self.assertEqual(link.reference.clean(mic, audio.level(mic)), mic)
        mouth.player.paused.clear()
        self.assertEqual(mouth.player.read(), outgoing)
        self.assertEqual(other.reference.clean(mic, audio.level(mic)), mic)
        self.assertLess(audio.level(link.reference.clean(mic, audio.level(mic))), 5)
        with patch("app.echo.time.monotonic", return_value=time.monotonic() + 2):
            self.assertEqual(link.reference.clean(mic, audio.level(mic)), mic)
            link.reference.expire()
        self.assertEqual(link.reference.clean(mic, audio.level(mic)), mic)

    def test_delayed_echo_and_operator_speaking_over_it(self):
        import audioop
        import random

        link, mouth = self._playing(self.atlas, self.roma)
        rng = random.Random(220)
        mouth.player.frames.put_nowait(bytes(audio.FRAME))
        for _ in range(18):
            mono = audioop.mul(rng.randbytes(audio.FRAME // 2), 2, .15)
            mouth.player.frames.put_nowait(audioop.tostereo(mono, 2, 1, 1))
        # Delay and shift the returning sound so packet boundaries no longer line up.
        sent = b"".join(mouth.player.read() for _ in range(19))
        for n in range(1, 13):
            at = n * audio.FRAME + 97 * 4
            echo = audioop.mul(sent[at:at + audio.FRAME], 2, .23)
            noise = audioop.mul(rng.randbytes(audio.FRAME), 2, .002)
            link.sink.write(USER, SimpleNamespace(pcm=audioop.add(echo, noise, 2)))
            self.assertLess(audio.level(link.sink.frames.get_nowait()[1]), 100)
            human = audioop.mul(rng.randbytes(audio.FRAME), 2, .018)
            link.sink.write(USER, SimpleNamespace(pcm=audioop.add(echo, human, 2)))
            got = link.sink.frames.get_nowait()[1]
            self.assertGreaterEqual(audio.level(got), audio.THRESHOLD)
            self.assertLess(audio.level(audioop.add(got, audioop.mul(human, 2, -1), 2)), 100)
        mouth.reference.expire(self.roma["session"])
        self.assertEqual(link.reference.clean(echo, audio.level(echo)), echo)

    async def _onsets(self, link, mouth, *, words=(), level=1000, gain=.2, uid=123):
        """A reply plays and comes back through the invited mic 200 ms later. `words` are the frames they talk over it.
        The real sink, echo check and listener run; only the clock and the transcription are fake."""
        import audioop
        import random

        rng, starts = random.Random(41), []
        clock = SimpleNamespace(now=1000.0)
        clock.monotonic = lambda: clock.now

        async def ignore(*_):
            pass

        async def onset(user, _):
            starts.append(user)

        def noise(loud):
            return audioop.mul(audioop.tostereo(rng.randbytes(audio.FRAME // 2), 2, 1, 1), 2, loud / 18918)

        with patch("app.echo.time", clock), patch("app.listening.time", clock), patch(
                "app.listening.Listener._drain", new=lambda *_: asyncio.Event().wait()):
            listener, played = audio.Listener(onset, ignore, ignore), []
            for n in range(90):
                clock.now += .02
                mouth.player.frames.put_nowait(noise(4000))
                played.append(mouth.player.read())
                mic = audioop.mul(played[n - 10], 2, gain) if n >= 10 else bytes(audio.FRAME)
                if n in words:
                    mic = audioop.add(mic, noise(level), 2)
                link.sink.write(SimpleNamespace(id=uid, bot=False), SimpleNamespace(pcm=mic))
                while not link.sink.frames.empty():
                    listener.feed(*link.sink.frames.get_nowait())
                await asyncio.sleep(0)
            await listener.close()
        return starts

    async def test_a_short_word_interrupts_and_the_reply_coming_back_does_not(self):
        for mouth in (self.atlas, self.roma):  # Atlas has the mic. Either of them can be the one talking.
            for name, words in (("only the reply", ()), ("stop", range(40, 52)), ("wait, and then stop", (*range(30, 42), *range(60, 72)))):
                with self.subTest(name, speaker=mouth["agent"]):
                    link, playing = self._playing(self.atlas, mouth)
                    self.assertEqual(await self._onsets(link, playing, words=words), ["123"] if words else [])
        link, playing = self._playing(self.atlas, self.roma)  # Someone who wasn't invited is never heard or compared.
        self.assertEqual(await self._onsets(link, playing, words=range(40, 52), uid=456), [])
        self.assertEqual((link.sink.heard, link.sink.filtered), (0, 0))

    async def test_played_audio_is_forgotten_on_leaving_and_reconnecting(self):
        import random

        frame = random.Random(7).randbytes(audio.FRAME)
        for how in ("close", "_repair"):
            with self.subTest(how):
                link, mouth = self._playing(self.atlas, self.roma)
                for call in (link, mouth):
                    call.connection = Mock(disconnect=AsyncMock())
                    call.connection.is_listening.return_value = False
                for _ in range(60):
                    link.reference.played(self.atlas["session"], frame)
                self.assertEqual(len(link.reference._recent), 40)  # 0.8 seconds, however long the reply is.
                link.reference.played(self.roma["session"], frame)
                mouth.player = None
                with patch.object(audio, "connect", AsyncMock()), patch.object(rooms, "leave"):
                    await getattr(mouth, how)()
                self.assertEqual({entry[1] for entry in link.reference._recent}, {self.atlas["session"]})  # Atlas is still in the room.
                with patch.object(audio, "connect", AsyncMock()), patch.object(rooms, "leave"):
                    await getattr(link, how)()
                self.assertFalse(link.reference._recent)
        self.assertNotIn("echo", " ".join(audio.Sink().summary().split()))

    def test_the_mic_log_separates_a_quiet_speaker_from_a_decrypt_failure_and_has_no_words(self):
        sink = audio.Sink(allowed_users={"123"})
        quiet = (300).to_bytes(2, "little", signed=True) * (audio.FRAME // 2)
        sink.write(USER, SimpleNamespace(pcm=quiet))
        sink.write(SimpleNamespace(id=9, bot=False), SimpleNamespace(pcm=FRAME))
        sink.undecrypted += 2
        self.assertEqual(sink.summary(),
                         f"mic packets=1 loudest=300 threshold={audio.THRESHOLD} undecrypted=2 turns=0")

    async def test_sustained_audio_is_bounded_and_recovers_at_silence_without_a_spliced_turn(self):
        channel = SimpleNamespace(id=11)
        connection = Mock(channel=channel, disconnect=AsyncMock())
        connection.is_listening.return_value = True
        call = audio.Call(channel, connection, self.atlas, Mock())
        await call._mic(True)
        first = call.sink
        speech = SimpleNamespace(pcm=FRAME)
        for unknown in (None, SimpleNamespace(id=2), SimpleNamespace(id=4, bot=True)):
            first.write(unknown, speech)
        self.assertTrue(first.frames.empty())
        for _ in range(audio.MAX_FRAMES * 5):
            first.write(USER, speech)
        self.assertTrue(first.overrun)
        self.assertEqual((first.high_water, first.frames.qsize()), (audio.MAX_FRAMES, audio.MAX_FRAMES))
        self.assertEqual(first.frames.get_nowait(), ("123", FRAME))
        await call._turn("123", "old", "A truncated command")
        call.dispatch.assert_not_called()
        await call._mic(True)
        self.assertIs(call.sink, first)
        first.last_packet = time.monotonic() - 2
        first.write(USER, SimpleNamespace(pcm=bytes(audio.FRAME)))
        await call._mic(True)
        self.assertIsNot(call.sink, first)
        connection.channel = SimpleNamespace(id=22)
        await call._turn("123", "new", "Words in a different room")
        call.dispatch.assert_not_called()
        await call.run()
        connection.disconnect.assert_awaited_once()
        self.assertIsNone(call.listener)
        self.assertTrue(rooms.beat(self.roma)["listener"])

    async def test_heartbeat_runs_during_blocked_intake_and_synthesis(self):
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        synthesizing = asyncio.Event()
        pulsed = asyncio.Event()
        release = threading.Event()

        def intake(*args):
            loop.call_soon_threadsafe(entered.set)
            release.wait(4)

        def synthesis(*args):
            loop.call_soon_threadsafe(synthesizing.set)
            release.wait(4)
            return [FRAME]

        bot = SimpleNamespace(agent_name="atlas", call=None, latency=0)
        item = queue(self.atlas, "Here is the property.")
        channel = SimpleNamespace(id=11)
        connection = Mock(channel=channel, disconnect=AsyncMock())
        call = audio.Call(channel, connection, self.atlas, Mock())
        with patch.object(gateway, "_intake", side_effect=intake), \
                patch.object(voice, "stream_frames", side_effect=synthesis), \
                patch.object(gateway.supervisor, "heartbeat", side_effect=pulsed.set):
            heartbeat = asyncio.create_task(gateway._heartbeat([bot]))
            request = asyncio.create_task(gateway.AgentBot.on_message(bot, message("Look up a record.")))
            try:
                await call._mouth(rooms.beat(self.atlas)["playing"], False)
                async with asyncio.timeout(2.5):
                    await asyncio.gather(entered.wait(), synthesizing.wait())
                    pulsed.clear()
                    await pulsed.wait()
                self.assertFalse(request.done())
                self.assertFalse(call.producer.done())
            finally:
                release.set()
                heartbeat.cancel()
                await asyncio.gather(request, heartbeat, return_exceptions=True)
                await call.close()
        self.assertEqual(bus.memory_snapshot()["tasks"][0]["id"], item["id"])

    async def test_bot_posts_are_ignored_and_practice_has_no_operator_tools(self):
        bot = SimpleNamespace(agent_name="atlas")
        with patch.object(gateway, "_intake") as intake:
            event = message("Run comps on the property.")
            event.author = SimpleNamespace(id=2, bot=True)
            await gateway.AgentBot.on_message(bot, event)
            event.author = USER
            event.webhook_id = 123
            await gateway.AgentBot.on_message(bot, event)
            intake.assert_not_called()
        self.say("Training mode", "enter")
        self.say("Run comps on this property", "training")
        with patch.object(rooms, "listening_state", return_value=(("atlas", "roma"), True)):
            self.say("Stop training", "exit")
        self.say("Look up this property", "real")
        entry, practice, exit_turn, actual = bus.due(("pending",))
        self.assertEqual([t["task_type"] for t in (entry, practice, exit_turn, actual)],
                         ["practice", "practice", "practice", "operator_message"])

        async def answer(*args, **kwargs):
            self.assertFalse(kwargs.get("tools"))
            yield "This is just practice."

        with patch("app.llm.aiter_text", answer), patch.object(runner, "_operator_reply") as operator:
            result = await runner.run_agent(load_agents()["atlas"], "practice", practice["payload"])
            self.assertEqual(result.text, "This is just practice.")
            operator.assert_not_called()


if __name__ == "__main__":
    unittest.main()
