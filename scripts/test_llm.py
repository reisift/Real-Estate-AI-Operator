"""Offline Messages and OpenRouter protocol checks. Run: python scripts/test_llm.py"""
from __future__ import annotations

import json
import os
import sys
import unittest
from copy import deepcopy
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
OLD = "anthropic:claude-sonnet-4-6"
SONNET = "anthropic:claude-sonnet-5-5"
ROUTER = "openrouter:example/skill"
# Exercise stale deployment settings without loading any credentials or dotenv files.
with patch("dotenv.load_dotenv", return_value=False), patch.object(
    os, "environ", {"MEMORY_BUS": "1", "AGENT_MODEL": OLD, "OPENROUTER_DATA_COLLECTION": "allow"}
):
    from app import config, llm, registry, spend
import starter_team  # noqa: E402

ASK = [{"role": "user", "content": "Check the county."}]
TOOLS = [
    {"name": "lookup", "input_schema": {"type": "object", "properties": {"county": {"type": "string"}}}},
    {"name": "web_search", "type": "web_search_20250305"},
]
THINKING = {"type": "thinking", "thinking": "", "signature": "signed-prefix"}
REDACTED = {"type": "redacted_thinking", "data": "opaque"}
LOOKUP = {"type": "tool_use", "id": "lookup_1", "name": "lookup", "input": {"county": "Wake"}}
ANSWER = {"type": "text", "text": "Five sales."}
NONE = {"type": "none"}


def after_tool(blocks: list[dict], call_id="lookup_1") -> list[dict]:
    return [
        *ASK,
        {"role": "assistant", "content": blocks},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": "5 sales"}]},
    ]


def claude(content=None, reason="end_turn", **fields) -> httpx.Response:
    return httpx.Response(200, json={
        "model": "claude-sonnet-5-5",
        "content": [ANSWER] if content is None else content,
        "stop_reason": reason,
        "usage": {"input_tokens": 100, "output_tokens": 10},
        **fields,
    })


def router(message, finish="stop", **fields) -> httpx.Response:
    return httpx.Response(200, json={
        "model": "example/skill",
        "choices": [{"message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 12, "cost": "0.0000217"},
        **fields,
    })


def block(index, start, *deltas) -> list[dict]:
    return [
        {"type": "content_block_start", "index": index, "content_block": start},
        *({"type": "content_block_delta", "index": index, "delta": delta} for delta in deltas),
        {"type": "content_block_stop", "index": index},
    ]


def stream(events, reason="end_turn", *, complete=True) -> httpx.Response:
    frames = [
        {"type": "message_start", "message": {"content": [], "usage": {"input_tokens": 80, "output_tokens": 1}}},
        {"type": "ping"},
        *events,
        {"type": "message_delta", "delta": {"stop_reason": reason}, "usage": {"input_tokens": 100, "output_tokens": 10}},
    ]
    if complete:
        frames.append({"type": "message_stop"})
    data = "".join(f"event: {frame['type']}\ndata: {json.dumps(frame)}\n\n" for frame in frames)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=data)


def setUpModule():
    starter_team.use()


def plain(messages):
    """What the model reads, without the cache marks."""
    out = []
    for m in messages:
        blocks = [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]
        out.append({**m, "content": [{k: v for k, v in b.items() if k != "cache_control"} for b in blocks]})
    return out


class ModelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sent: list[dict] = []
        self.requests: list[httpx.Request] = []
        self.replies: list[httpx.Response | Exception] = []
        self.enterContext(patch.object(config, "ANTHROPIC_API_KEY", "offline"))
        self.enterContext(patch.object(config, "OPENROUTER_API_KEY", "offline"))
        transport = httpx.MockTransport(self.respond)
        client = self.enterContext(httpx.Client(transport=transport, trust_env=False))
        async_client = partial(httpx.AsyncClient, transport=transport, trust_env=False)
        self.enterContext(patch.object(httpx, "post", client.post))
        self.enterContext(patch.object(httpx, "AsyncClient", async_client))
        self.enterContext(patch.object(httpx, "get", side_effect=AssertionError("unexpected price lookup")))

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.sent.append(json.loads(request.content))
        self.assertTrue(self.replies, "unexpected model request")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def offline_runner(self, tools):
        from app import runner

        self.enterContext(patch.object(runner, "_chat_system", return_value="agent"))
        self.enterContext(patch.object(runner, "_team_system", return_value="team"))
        self.enterContext(patch.object(runner.scope, "question", return_value=""))
        self.enterContext(patch.object(runner.brain, "opened_note", return_value=""))
        self.enterContext(patch.object(runner.skills, "active_skills", return_value=[]))
        self.enterContext(patch.object(runner.skills, "tools_for", return_value=tools))
        self.enterContext(patch.object(runner.jobs, "is_background_tool", return_value=False))
        return runner

    async def test_chat_voice_handoff_team_specialist_and_job_summary(self):
        runner = self.offline_runner([])
        agent = registry.Agent("atlas", Path("."), model=OLD)
        ask = {"text": "Check the county.", "history": [], "channel_id": ""}
        for extra in ({}, {"voice": True}, {"handed_off_by": "diggs"}, {"kind": "specialist", "internal": True}):
            self.replies.append(claude([THINKING, ANSWER]))
            result = await runner.run_agent(agent, extra.get("kind", "operator_message"), ask | extra)
            self.assertEqual(result.calls[-1]["model"], SONNET)
            self.assertEqual(result.reply, ANSWER["text"])
            self.assertEqual(self.sent[-1]["thinking"]["type"], "between_tools" if extra.get("voice") else "adaptive")
        self.replies.extend([claude([THINKING, ANSWER]), claude([THINKING, ANSWER])])
        team = runner._team_reply(agent, ask | {"transcript": ["Check the county."]})
        self.assertEqual(team.reply, ANSWER["text"])
        summary, usage = runner.jobs._summarize(agent, ask=ask["text"], label="sales", raw="5 sales", is_error=False)
        self.assertEqual((summary, usage["model"]), (ANSWER["text"], SONNET))
        self.assertEqual([body["model"] for body in self.sent], [config.AGENT_MODEL] * 6)

    def test_interactive_and_scheduled_skill_run_once_on_every_route(self):
        from app import skills

        pull = Mock(return_value={"ok": True, "sales": 5})
        tool = skills.Tool("lookup", "offline", TOOLS[0], pull)
        runner = self.offline_runner([tool])
        agent = registry.Agent("atlas", Path("."), model=OLD)
        front = {"model": {"primary": ROUTER, "fallback": OLD}}
        self.enterContext(patch.object(skills, "skill_frontmatter", return_value=front))
        for scheduled in (False, True):
            for route in ("success", "missing_key", "failure"):
                with self.subTest(scheduled=scheduled, route=route):
                    pull.reset_mock()
                    if not scheduled:
                        self.replies.append(claude([THINKING, LOOKUP], "tool_use"))
                    if route == "failure":
                        self.replies.append(router({"content": ""}, "length"))
                    self.replies.append(router({"content": ANSWER["text"]}) if route == "success" else claude([THINKING, ANSWER]))
                    with patch.object(config, "OPENROUTER_API_KEY", "" if route == "missing_key" else "offline"):
                        if scheduled:
                            result = runner._scheduled_skill(agent, {"skill": "offline"})
                        else:
                            result = runner._operator_reply(agent, {"text": "Check the county.", "history": []})
                    pull.assert_called_once()
                    self.assertEqual(result.reply, ANSWER["text"])
                    self.assertEqual(result.calls[-1]["model"], ROUTER if route == "success" else SONNET)
                    self.assertEqual(result.calls[-1]["skill"], "offline")
                    self.assertEqual(any(call.get("failed") for call in result.calls), route == "failure")
                    self.assertAlmostEqual(result.cost_usd, sum(c["cost_usd"] for c in result.calls))
                    self.assertFalse(self.replies)

    def test_exhaustion_preserves_earlier_tool_round_and_both_billed_failures(self):
        from app import skills

        pull = Mock(return_value={"ok": True, "sales": 5})
        runner = self.offline_runner([skills.Tool("lookup", "offline", TOOLS[0], pull)])
        agent = registry.Agent("atlas", Path("."))
        for scheduled in (False, True):
            with self.subTest(scheduled=scheduled):
                pull.reset_mock()
                if not scheduled:
                    self.replies.append(claude([THINKING, LOOKUP], "tool_use"))
                self.replies.extend([router({"content": "partial"}, "length"), claude([THINKING], "max_tokens")])
                with self.assertRaises(llm.LLMError) as caught:
                    if scheduled:
                        runner._scheduled_skill(agent, {"skill": "offline"}, [ROUTER, SONNET])
                    else:
                        runner._operator_reply(agent, {"text": "Check the county.", "history": []}, [ROUTER, SONNET])
                self.assertEqual(len(caught.exception.failed), 2)
                calls = caught.exception.calls
                expected = [] if scheduled else [(SONNET, False, 0.0003)]
                expected.extend([(ROUTER, True, 0.0000217), (SONNET, True, 0.0003)])
                self.assertEqual([(c["model"], c.get("failed", False), c["cost_usd"]) for c in calls], expected)
                self.assertTrue(all(c["skill"] == "offline" and c["agent"] == "atlas" and "error" not in c for c in calls))
                pull.assert_called_once()
                self.assertFalse(self.replies)

    def test_team_pitch_and_legacy_summary_keep_charges_when_the_model_fails(self):
        from app import skills

        tool = skills.Tool("lookup", "offline", TOOLS[0], Mock(return_value={"ok": True, "sales": 5}))
        runner = self.offline_runner([tool])
        agent = registry.Agent("atlas", Path("."))
        self.replies.extend([claude(), *(claude([THINKING], "max_tokens") for _ in range(3))])
        with self.assertRaises(llm.LLMError) as team:
            runner._team_chat({"present": ["atlas", "roma"], "text": "Discuss the market.", "history": []})
        self.assertEqual([(c["agent"], c.get("failed", False)) for c in team.exception.calls],
                         [("atlas", False), ("roma", True)])
        with patch.object(runner, "_shared_context", return_value=[]), self.assertRaises(llm.LLMError) as pitch:
            runner._pitch_datasift(agent, {"chain_full": ["atlas"]})
        self.assertEqual(pitch.exception.calls[0]["agent"], "atlas")
        self.assertTrue(pitch.exception.calls[0]["failed"])
        legacy = runner._skill_job(agent, {"tool": "lookup", "skill": "offline", "args": {"county": "Wake"}})
        self.assertIn("couldn't summarize", legacy.reply)
        self.assertEqual((legacy.turns, legacy.cost_usd), (1, 0.0003))
        self.assertTrue(legacy.calls[0]["failed"])
        self.assertNotIn("max_tokens", str(legacy))
        tool.run.assert_called_once()
        self.assertFalse(self.replies)

    def test_two_resumes_append_only_new_evidence_and_cannot_restore_a_removed_tool(self):
        from app import skills

        tool = skills.Tool("lookup", "offline", TOOLS[0], Mock())
        runner = self.offline_runner([tool])
        self.enterContext(patch.object(runner.jobs, "is_background_tool", return_value=True))
        agent = registry.Agent("atlas", Path("."))
        second = LOOKUP | {"id": "lookup_2", "input": {"county": "Durham"}}
        removed = LOOKUP | {"id": "lookup_3", "input": {"county": "Orange"}}
        self.replies.extend([
            claude([THINKING, REDACTED, LOOKUP], "tool_use"), claude([THINKING, second], "tool_use"),
            claude([removed], "tool_use"), claude(),
        ])
        ask = {"text": "Compare sales by county.", "history": []}
        first = runner._operator_reply(agent, ask, [SONNET])
        facts = {first.children[0]["retry_key"]: {"agent": "atlas", "ok": True, "facts": "Wake result"},
                 "late": {"agent": "diggs", "ok": True, "facts": "Record result"}}
        follow = ask | {"checkpoint": first.checkpoint, "resume": True, "findings": facts,
                        "questions": ["What was the total?"], "additions": ["Check the record too."]}
        again = runner._operator_reply(agent, follow, [SONNET])
        self.assertEqual(again.checkpoint["prompt"], first.checkpoint["prompt"])
        facts[again.children[0]["retry_key"]] = {"agent": "atlas", "ok": True, "facts": "Durham result"}
        with patch.object(skills, "tools_for", return_value=[]):
            final = runner._operator_reply(agent, follow | {
                "checkpoint": again.checkpoint, "questions": [*follow["questions"], "How many came back?"],
            })
        self.assertFalse(final.children)
        tool.run.assert_not_called()
        self.assertEqual(final.reply, ANSWER["text"])
        original, resumed, last, denied = self.sent
        self.assertEqual(last["tools"], original["tools"])
        # The cache mark moves to the newest turn. Everything before it is byte for byte the same.
        self.assertEqual(plain(last["messages"][:-2]), plain(resumed["messages"]))
        for body in (original, resumed, last):
            self.assertEqual(str(body["messages"]).count("cache_control"), 1)
            self.assertIn("cache_control", body["messages"][-1]["content"][-1])
        self.assertEqual(resumed["messages"][-2]["content"], [THINKING, REDACTED, LOOKUP])
        for text in ("Wake result", "Durham result", "Record result", "Check the record too.", "What was the total?"):
            self.assertEqual(str(last["messages"]).count(text), 1)
        self.assertIn("How many came back?", last["messages"][-1]["content"][-1]["text"])
        self.assertTrue(denied["messages"][-1]["content"][0]["is_error"])
        self.assertIn("Unknown tool", denied["messages"][-1]["content"][0]["content"])

    def test_restore_keeps_a_plain_text_turn(self):
        from app import runner

        messages = []
        runner._restore(
            {"checkpoint": {"tail": [
                {"role": "user", "content": "Rank the Duval zips."},
                {"role": "assistant", "content": [LOOKUP]},
                {"role": "user", "content": [{"tool_use_id": "lookup_1", "pending": "read-1"}]},
            ]}, "resume": True, "findings": {"read-1": {"ok": True, "facts": "39 zips"}}},
            messages, [],
        )
        self.assertEqual(messages[0], {"role": "user", "content": "Rank the Duval zips."})
        self.assertEqual(messages[2]["content"][0]["type"], "tool_result")
        self.assertIn("39 zips", messages[2]["content"][0]["content"])

    def test_agent_pin_and_live_aliases(self):
        self.assertEqual(config.AGENT_MODEL, "claude-sonnet-5-5")
        self.assertEqual(config.model_spec(), SONNET)
        self.assertEqual(config.model_spec(ROUTER), ROUTER)
        agents = registry.load_agents()
        self.assertTrue({"atlas", "diggs", "quinn", "reed", "roma"} <= agents.keys())
        for agent in agents.values():
            self.assertEqual(agent.model, config.AGENT_MODEL)
            self.assertEqual(agent.model_id, config.AGENT_MODEL)
            self.assertEqual(agent.model_spec, SONNET)
        for value in (None, OLD, "claude-sonnet-4-6", "anthropic/claude-sonnet-4.6", "openrouter:anthropic/claude-sonnet-4.6:fast"):
            self.assertEqual(config.model_spec(value), SONNET)
            self.assertEqual(registry.Agent("test", Path("."), model=value).model_spec, SONNET)
        self.assertEqual(registry.Agent("test", Path("."), model=ROUTER).model_spec, SONNET)

    def test_history_uses_original_prices_and_version(self):
        self.assertEqual(llm.price_per_million(OLD), (3, 15))
        self.assertEqual(llm.price_per_million(SONNET), (2, 10))
        calls = spend.billable([{"model": OLD, "cost_usd": 1}, {"model": SONNET, "cost_usd": 2}])
        rows = [{"id": "one", "agent": "roma", "cost_usd": 3, "calls": calls}]
        for version, price in [("4.6", "$1.00"), ("5.5", "$2.00")]:
            question = f"How much have I spent on Sonnet {version}?"
            self.assertTrue(spend.is_question(question))
            self.assertIn(price, spend.report(rows, question))
        self.assertIn(OLD, spend.report(rows, "How much have I spent?"))

    def test_rounded_voice_total_does_not_create_a_historical_model(self):
        calls = [{"model": SONNET, "cost_usd": 0.00017}]
        rows = [{"id": "one", "agent": "roma", "cost_usd": 0.0002, "calls": calls}]
        self.assertNotIn("Earlier tasks", spend.report(rows, "How much have I spent?"))

    def test_chat_tools_preserve_signatures_and_bill_cache_and_web(self):
        blocks = [THINKING, REDACTED, LOOKUP]
        usage = {
            "input_tokens": 100, "cache_read_input_tokens": 200, "cache_creation_input_tokens": 90,
            "cache_creation": {"ephemeral_1h_input_tokens": 40, "ephemeral_5m_input_tokens": 50},
            "output_tokens": 25, "server_tool_use": {"web_search_requests": 2},
        }
        self.replies.extend([claude(blocks, "tool_use", usage=usage), claude([THINKING, ANSWER])])
        first = llm.complete(OLD, system="agent", messages=ASK, tools=TOOLS, tool_choice={"type": "tool", "name": "lookup"})
        self.assertEqual(first.content, blocks)
        self.assertEqual(first.text, "")
        self.assertEqual((first.input_tokens, first.output_tokens), (390, 25))
        self.assertAlmostEqual(first.cost_usd, 0.02 + (200 + 20 + 160 + 125 + 250) / 1e6)
        last = llm.complete(SONNET, system="agent", messages=after_tool(first.content), tools=TOOLS, tool_choice=NONE)
        self.assertEqual(last.text, "Five sales.")
        self.assertEqual(self.sent[0]["tool_choice"], {"type": "auto"})
        self.assertEqual(self.sent[1]["tool_choice"], NONE)
        self.assertEqual(self.sent[1]["messages"], after_tool(blocks))
        self.assertEqual(self.sent[0]["messages"][-1]["content"][-1]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("cache_control", str(self.sent[1]["messages"]))  # No tool round follows this one.
        for request, body in zip(self.requests, self.sent, strict=True):
            self.assertEqual(request.headers["anthropic-version"], "2026-10-21")
            self.assertEqual(body["model"], config.AGENT_MODEL)
            self.assertEqual(body["tools"], TOOLS)
            self.assertEqual(body["output_config"], {"effort": "medium"})
            self.assertEqual(body["thinking"], {"type": "adaptive"})
            self.assertGreater(body["max_tokens"], 1200)
            self.assertFalse({"temperature", "top_k", "top_p", "fallbacks"} & body.keys())
            self.assertEqual(body["system"], [{"type": "text", "text": "agent", "cache_control": {"type": "ephemeral"}}])

    def test_cache_break_splits_anthropic_system_and_vanishes_for_openrouter(self):
        system = "shared brain" + llm.CACHE_BREAK + "lane" + llm.CACHE_BREAK + "persona"
        blocks = llm._system_blocks(system)
        self.assertEqual([b["text"] for b in blocks], ["shared brain", "lane", "persona"])
        self.assertTrue(all(b["cache_control"] == {"type": "ephemeral"} for b in blocks))
        many = llm.CACHE_BREAK.join(f"part {i}" for i in range(6))
        self.assertEqual(sum("cache_control" in b for b in llm._system_blocks(many)), 4)
        sent = llm._to_openai_messages(system, [])[0]["content"]
        self.assertNotIn("cache-break", sent)
        self.assertEqual(sent, "shared brain\n\nlane\n\npersona")

    def test_voice_pause_is_not_a_completed_answer(self):
        blocks = [THINKING, {"type": "server_tool_use", "id": "search", "name": "web_search", "input": {"query": "Wake"}}]
        self.replies.extend([claude(blocks, "pause_turn"), claude()])
        first = llm.complete(OLD, system="voice", messages=ASK, tools=TOOLS, voice=True)
        self.assertEqual(first.stop_reason, "pause_turn")
        messages = [*ASK, {"role": "assistant", "content": first.content}]
        llm.complete_with_fallback([OLD], system="voice", messages=messages, tools=TOOLS, voice=True)
        self.assertEqual(self.sent[-1]["messages"][-1]["content"], blocks)
        for body in self.sent:
            self.assertEqual(body["thinking"], {"type": "between_tools"})
            self.assertEqual(body["output_config"], {"effort": "medium"})

    def test_unusable_or_refused_responses_keep_their_charges(self):
        for reason in ("end_turn", "max_tokens", "model_context_window_exceeded", "tool_use"):
            self.replies.append(claude([THINKING], reason))
            with self.assertRaises(llm.LLMError) as error:
                llm.complete(SONNET, system="", messages=ASK)
            self.assertEqual(error.exception.usage["cost_usd"], 0.0003)
        for category, cost in (("general_harms", 0), ("reasoning_extraction", 0.0003)):
            self.replies.append(claude([], "refusal", stop_details={"category": category}))
            with self.assertRaisesRegex(llm.LLMError, "refusal") as error:
                llm.complete(SONNET, system="", messages=ASK)
            self.assertEqual(error.exception.usage["cost_usd"], cost)

    async def test_stream_only_speaks_text_and_uses_cumulative_usage(self):
        events = [
            *block(0, {"type": "thinking", "thinking": "", "signature": ""},
                   {"type": "thinking_delta", "thinking": "private update"}, {"type": "signature_delta", "signature": "signed"}),
            *block(1, REDACTED),
            *block(2, {"type": "text", "text": ""}, {"type": "text_delta", "text": "Five "}, {"type": "text_delta", "text": "sales."}),
        ]
        self.replies.append(stream(events))
        turns = []
        speech = llm.aiter_text(OLD, system="voice", messages=ASK, on_response=turns.append)
        self.assertEqual(await anext(speech), "Five ")
        self.assertFalse(turns)
        self.assertEqual([chunk async for chunk in speech], ["sales."])
        self.assertEqual(turns[0].content[0], {"type": "thinking", "thinking": "private update", "signature": "signed"})
        self.assertEqual(turns[0].usage()["cost_usd"], 0.0003)
        self.assertEqual(self.sent[0]["model"], config.AGENT_MODEL)
        self.assertEqual(self.sent[0]["thinking"], {"type": "between_tools"})
        self.assertEqual(self.sent[0]["output_config"], {"effort": "medium"})
        self.assertTrue(self.sent[0]["stream"])
        self.assertGreater(self.sent[0]["max_tokens"], 180)

    async def test_streamed_tool_round_trip(self):
        preamble = {"type": "text", "text": "Checking."}
        events = [
            *block(0, {"type": "thinking", "thinking": ""}, {"type": "signature_delta", "signature": THINKING["signature"]}),
            *block(1, REDACTED),
            *block(2, preamble),
            *block(3, LOOKUP | {"input": {}}, {"type": "input_json_delta", "partial_json": '{"county":'},
                   {"type": "input_json_delta", "partial_json": '"Wake"}'}),
        ]
        self.replies.extend([stream(events, "tool_use"), stream(block(0, ANSWER))])
        turns = []
        first = llm.aiter_text(SONNET, system="voice", messages=ASK, tools=TOOLS, on_response=turns.append)
        self.assertEqual([chunk async for chunk in first], [])
        self.assertEqual(turns[0].stop_reason, "tool_use")
        second = llm.aiter_text(SONNET, system="voice", messages=after_tool(turns[0].content), tools=TOOLS, tool_choice=NONE)
        self.assertEqual([chunk async for chunk in second], ["Five sales."])
        self.assertEqual(self.sent[1]["messages"], after_tool([THINKING, REDACTED, preamble, LOOKUP]))
        self.assertEqual(self.sent[1]["tools"], self.sent[0]["tools"])

    async def test_broken_stream_does_not_release_a_partial_tool(self):
        self.replies.extend([
            stream(block(0, LOOKUP), "tool_use", complete=False),
            stream(block(0, LOOKUP)[:-1], "tool_use"),
            stream([{"type": "error", "error": {"message": "private details"}}]),
            stream(block(0, LOOKUP, {"type": "input_json_delta", "partial_json": "{"}), "tool_use"),
        ])
        for _ in range(len(self.replies)):
            turns = []
            with self.assertRaises(llm.LLMError) as error:
                async for _ in llm.aiter_text(SONNET, system="", messages=ASK, tools=TOOLS, on_response=turns.append):
                    self.fail("partial output")
            self.assertNotIn("private details", str(error.exception))
            self.assertGreater(error.exception.usage["cost_usd"], 0)
            self.assertFalse(turns)

    async def test_broken_practice_and_seller_streams_stay_tool_free_and_bill_once(self):
        from app import runner, talk

        operator = self.enterContext(patch.object(runner, "_operator_reply"))
        voice = self.enterContext(patch.object(runner, "iter_operator_voice"))
        tool = self.enterContext(patch.object(runner.skills, "run_tool"))
        for mode in ("training", "seller"):
            with self.subTest(mode=mode):
                self.replies.append(stream([{"type": "error", "error": {"message": "private provider detail"}}]))
                calls = []
                lines = [s async for s in talk.lines("reed", "Run comps on my house.", "call", mode=mode, calls=calls)]
                self.assertEqual(lines, ["I missed that. Could you repeat it?"])
                self.assertNotIn("tools", self.sent[-1])
                self.assertNotIn("private provider detail", str(calls))
                call, = calls
                self.assertEqual((call["agent"], call["model"], call["cost_usd"]), ("reed", SONNET, 0.00017))
                self.assertTrue(call["failed"])
                self.assertNotIn("error", call)
        self.assertEqual(len(self.sent), 2)
        operator.assert_not_called()
        voice.assert_not_called()
        tool.assert_not_called()

    def test_openrouter_privacy_and_completed_tool_translation(self):
        history = after_tool([THINKING, REDACTED, LOOKUP])
        self.replies.append(router({"content": "Five sales.", "reasoning": "not visible"}))
        reply = llm.complete_with_fallback([ROUTER, OLD], system="skill", messages=history, tools=TOOLS, tool_choice=NONE, timeout=45)
        self.assertEqual(reply.model, ROUTER)
        self.assertEqual(reply.content, [ANSWER])
        self.assertEqual(reply.usage()["cost_usd"], 0.0000217)
        self.assertFalse(reply.failed)
        body, = self.sent
        self.assertEqual(body["provider"], {"data_collection": "deny", "zdr": True, "require_parameters": True})
        self.assertEqual(self.requests[0].extensions["timeout"]["read"], 45)
        self.assertNotIn("signed-prefix", str(body))
        self.assertNotIn("opaque", str(body))
        self.assertEqual([t["function"]["name"] for t in body["tools"]], ["lookup"])
        self.assertEqual(body["tool_choice"], "none")
        self.assertEqual(body["messages"][-1], {"role": "tool", "tool_call_id": "lookup_1", "content": "5 sales"})
        self.assertEqual(body["messages"][-2]["tool_calls"][0]["id"], "lookup_1")

    def test_openrouter_bills_the_serving_model_and_accepts_zero_cost(self):
        self.replies.append(router({"content": "Five sales."}, model="example/versioned", usage={"cost": 0, "prompt_tokens": 40}))
        reply = llm.complete(ROUTER, system="", messages=ASK, tools=[TOOLS[1]], tool_choice=NONE)
        self.assertEqual(reply.usage()["model"], "openrouter:example/versioned")
        self.assertEqual(reply.cost_usd, 0)
        self.assertNotIn("tools", self.sent[0])
        self.assertNotIn("tool_choice", self.sent[0])

    def test_openrouter_tool_reasoning_only_goes_back_to_same_model(self):
        details = [{"type": "reasoning.encrypted", "data": "private-state"}]
        call = {"id": "router_1", "type": "function", "function": {"name": "lookup", "arguments": '{"county":"Wake"}'}}
        first = router({"tool_calls": [call], "reasoning_details": details}, "tool_calls")
        self.replies.extend([first, router({"content": "Five sales."}), claude()])
        choice = {"type": "tool", "name": "lookup"}
        result = llm.complete(ROUTER, system="", messages=ASK, tools=TOOLS, tool_choice=choice)
        self.assertEqual(result.stop_reason, "tool_use")
        self.assertEqual(self.sent[0]["tool_choice"], {"type": "function", "function": {"name": "lookup"}})
        messages = after_tool(result.content, "router_1")
        llm.complete(ROUTER, system="", messages=messages, tools=TOOLS)
        llm.complete(SONNET, system="", messages=messages, tools=TOOLS)
        self.assertEqual(self.sent[1]["messages"][-2]["reasoning_details"], details)
        self.assertNotIn("private-state", str(self.sent[2]))
        self.assertEqual(self.sent[2]["messages"][-2]["content"], [LOOKUP | {"id": "router_1"}])

    def test_missing_key_skips_openrouter_and_stale_aliases(self):
        self.replies.append(claude())
        with patch.object(config, "OPENROUTER_API_KEY", ""):
            reply = llm.complete_with_fallback([ROUTER, "openrouter:anthropic/claude-sonnet-4.6", OLD, SONNET], system="", messages=ASK)
        self.assertEqual(reply.model, SONNET)
        self.assertEqual([req.url.host for req in self.requests], ["api.anthropic.com"])
        self.assertEqual(self.sent[0]["model"], config.AGENT_MODEL)

    def test_provider_failure_reuses_results_and_keeps_billed_attempts(self):
        history = after_tool([THINKING, LOOKUP])
        malformed = {"id": "router_2", "function": {"name": "lookup", "arguments": "{"}}
        for failure, expected in (
            (httpx.Response(503, text="private details"), 0),
            (httpx.ReadTimeout("private details"), 0),
            (httpx.Response(200, content=b"broken JSON"), 0),
            (router({"content": "unfinished"}, "length"), 0.0000217),
            (router({"reasoning": "not an answer"}), 0.0000217),
            (router({"content": [{"text": "not a chat reply"}]}), 0.0000217),
            (router({"tool_calls": [malformed]}, "tool_calls"), 0.0000217),
        ):
            self.replies.extend([failure, claude()])
            response = llm.complete_with_fallback([ROUTER, OLD, SONNET], system="", messages=history, tools=TOOLS)
            self.assertEqual(plain(self.sent[-1]["messages"]), plain(history))
            self.assertEqual(response.model, SONNET)
            self.assertEqual(response.text, "Five sales.")
            self.assertNotIn("private details", str(response.failed))
            calls = spend.billable([*response.failed, response.usage()])
            self.assertEqual([c["model"] for c in calls], [ROUTER, SONNET])
            self.assertTrue(calls[0]["failed"])
            self.assertEqual(calls[0]["cost_usd"], expected)
            self.assertEqual(calls[1]["cost_usd"], 0.0003)

    def test_failure_chain_deduplicates_claude_and_rejects_tool_replay(self):
        for call_id in ("lookup_1", "new_id"):
            self.replies.extend([router({}, choices=[]), claude([LOOKUP | {"id": call_id}], "tool_use")])
            with self.assertRaises(llm.LLMError) as error:
                llm.complete_with_fallback([ROUTER, OLD, SONNET], system="", messages=after_tool([LOOKUP]), tools=TOOLS)
            self.assertEqual([attempt["model"] for attempt in error.exception.failed], [ROUTER, SONNET])
            self.assertIn("repeated", str(error.exception))
        self.assertEqual(len(self.sent), 4)


class BrainTierTests(unittest.TestCase):
    """Core goes to everyone, a lane to one agent, and the shelf opens only when asked for."""

    def setUp(self):
        from app import brain, runner

        self.brain, self.runner = brain, runner
        self.agents = registry.load_agents()

    def test_lane_pages_reach_only_their_agent(self):
        roma = "\n".join(self.runner._shared_context(self.agents["roma"]))
        atlas = "\n".join(self.runner._shared_context(self.agents["atlas"]))
        self.assertIn("## datasift/methodology-comps.md", roma)
        self.assertNotIn("## datasift/methodology-comps.md", atlas)
        self.assertIn("[[datasift/methodology-comps]]", atlas)
        core = self.brain.render()
        self.assertTrue(roma.startswith(atlas.split(llm.CACHE_BREAK)[0]))
        self.assertIn(llm.CACHE_BREAK, atlas)
        self.assertNotIn("## datasift/acquisitions.md", core)

    def test_pitch_gets_its_page_and_shelf_opens_for_outside_lanes(self):
        pitch = "\n".join(self.runner._shared_context(self.agents["atlas"], extra=("datasift/why-its-cool.md",)))
        self.assertIn("## datasift/why-its-cool.md", pitch)
        atlas_skip = self.brain.loaded(self.agents["atlas"].brain)
        roma_skip = self.brain.loaded(self.agents["roma"].brain)
        ask = "How do you comp a house for ARV?"
        self.assertIn("## datasift/methodology-comps.md", self.brain.opened_note(ask, skip=atlas_skip))
        self.assertNotIn("## datasift/methodology-comps.md", self.brain.opened_note(ask, skip=roma_skip))

    def test_room_without_tools_opens_the_best_search_hit(self):
        ask = "Operator: what happens with heirs on an inherited house?"
        skip = self.brain.loaded()
        self.assertEqual(self.brain.opened_note("hey", skip=skip, can_search=False), "")
        note = self.brain.opened_note(ask, skip=skip, can_search=False)
        self.assertTrue(note.startswith("Opened from the brain"))
        self.assertFalse(any(f"## {rel}\n" in note for rel in skip))


class SkillTierTests(unittest.TestCase):
    """A long SKILL.md is a summary until its tool is first called, then the runbook comes back first."""

    def setUp(self):
        from app import runner, skills

        self.runner, self.skills = runner, skills
        self.roma = registry.load_agents()["roma"]

    def test_long_runbooks_are_summaries_and_short_ones_stay(self):
        system = self.runner._chat_system(self.roma, {"channel_id": "x"}, self.skills.tools_for(self.roma), None)
        self.assertIn("# Skill: datasift-account (SKILL.md)", system)
        self.assertIn("# Skill: real-estate-comping (summary)", system)
        self.assertNotIn("# Skill: real-estate-comping (SKILL.md)", system)
        scheduled = self.runner._chat_system(self.roma, {"channel_id": "x"}, [], None,
                                             open_skills={"lead-management-kpi-qa"})
        self.assertIn("# Skill: lead-management-kpi-qa (SKILL.md)", scheduled)
        atlas = registry.load_agents()["atlas"]
        self.assertTrue(self.skills.loads_inline(atlas, "doors-to-deal"))

    def test_first_call_returns_the_runbook_and_the_second_runs(self):
        run = Mock(return_value={"ok": True, "arv": 315000})
        tool = self.skills.Tool("real_estate_comping", "real-estate-comping",
                                {"name": "real_estate_comping", "input_schema": {"type": "object"}}, run)
        use = {"type": "tool_use", "name": tool.name, "input": {"address": "1 Main St"}}
        replies = [
            llm.LLMResponse(content=[use | {"id": "a"}], stop_reason="tool_use", model=SONNET),
            llm.LLMResponse(content=[use | {"id": "b"}], stop_reason="tool_use", model=SONNET),
            llm.LLMResponse(content=[ANSWER], stop_reason="end_turn", model=SONNET),
        ]
        sent: list[list[dict]] = []

        def complete(agent, models, calls, **request):
            sent.append(deepcopy(request["messages"]))
            calls.append({"cost_usd": 0.0, "model": SONNET})
            return replies.pop(0)

        payload = {"text": "Run comps on 1 Main St", "channel_id": ""}
        with patch.object(self.skills, "tools_for", return_value=[tool]), \
                patch.object(self.runner.jobs, "is_background_tool", return_value=False), \
                patch.object(self.runner, "_operator_context", return_value=([], "")), \
                patch.object(self.runner, "_complete", side_effect=complete), \
                patch.object(config, "ANTHROPIC_API_KEY", "test"):
            result = self.runner._operator_reply(self.roma, payload)
        self.assertEqual(result.reply, "Five sales.")
        run.assert_called_once()
        first_result = sent[1][-1]["content"][0]["content"]
        self.assertTrue(first_result.startswith("SKILL.md opened: real-estate-comping"))
        self.assertEqual(self.skills.opened_skills(sent[2]), {"real-estate-comping"})


if __name__ == "__main__":
    unittest.main()
