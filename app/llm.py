"""One call interface for every model the team uses.

Model specs (see reference/models.md):
  anthropic:<id>     Anthropic API directly, ANTHROPIC_API_KEY
  openrouter:<id>    OpenRouter, OPENROUTER_API_KEY            (e.g. openrouter:openai/gpt-6-luna)

Messages and tools are always in Anthropic's shape; OpenRouter calls are translated
to and from its OpenAI-compatible format. Every response carries token counts and USD cost.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import sys
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

import httpx

from . import config

_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
_OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"

# Direct Anthropic rates, USD per million tokens. Keep old rates for historical reports.
_STATIC_PRICES = {
    "anthropic/claude-sonnet-4.6": (3.0, 15.0),
    "anthropic/claude-sonnet-5.5": (2.0, 10.0),
    "anthropic/claude-haiku-5.5": (0.10, 0.50),
    "anthropic/claude-opus-5.5": (4.0, 20.0),
}

_price_cache: dict[str, tuple[float, float]] | None = None

# Put this between system-prompt sections that stay the same across calls. Anthropic caches
# everything up to each break; other providers get a blank line instead.
CACHE_BREAK = "\n\n<!-- cache-break -->\n\n"
_MAX_CACHE_BREAKS = 4


def _system_blocks(system: str, breaks: int = _MAX_CACHE_BREAKS) -> str | list[dict]:
    parts = [part.strip() for part in (system or "").split(CACHE_BREAK)]
    parts = [part for part in parts if part]
    if not parts:
        return system
    blocks: list[dict] = [{"type": "text", "text": part} for part in parts]
    for block in blocks[-breaks:]:
        block["cache_control"] = {"type": "ephemeral"}
    return blocks


def _cache_history(history: list[dict]) -> list[dict]:
    """Mark the newest turn, so the next tool round reads everything before it at the cache price.
    Without this, each round pays full price again for every result already in the conversation."""
    if not history or history[-1]["role"] != "user":
        return history
    content = history[-1]["content"]
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
    if not blocks or blocks[-1].get("type") not in ("text", "tool_result") or blocks[-1].get("text") == "":
        return history
    blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
    return [*history[:-1], {**history[-1], "content": blocks}]


class LLMError(RuntimeError):
    def __init__(self, message: str, usage: dict | None = None, *, failed: list[dict] | None = None):
        super().__init__(message)
        self.usage = usage
        self.failed = failed if failed is not None else ([usage] if usage else [])
        # The runner may also have completed earlier rounds of this task.
        # Keep those separate from the failed provider chain used by benchmarks.
        self.calls: list[dict] = self.failed


@dataclass
class LLMResponse:
    content: list[dict]  # Append unchanged to the conversation, including empty signed thinking.
    stop_reason: str  # "tool_use", "pause_turn", or a completed answer
    model: str  # the spec that answered
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    failed: list[dict] = field(default_factory=list)  # earlier attempts, including their charges

    @property
    def text(self) -> str:
        """Only user-visible blocks. Never read a thinking summary or tool input aloud."""
        return "\n".join(b.get("text") or "" for b in self.content if b.get("type") == "text").strip()

    def error(self, reason: str) -> LLMError:
        return LLMError(reason, self.usage() | {"failed": True, "error": reason})

    def usage(self) -> dict:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 9),
            "seconds": round(self.seconds, 2),
        }


def _log(msg: str) -> None:
    print(f"[llm] {msg}", file=sys.stderr, flush=True)


def parse_spec(spec: str) -> tuple[str, str]:
    provider, sep, model = (spec or "").partition(":")
    if not sep or provider not in ("anthropic", "openrouter") or not model:
        raise LLMError(f"Bad model spec '{spec}'. Use anthropic:<id> or openrouter:<id>.")
    return provider, model


def available(spec: str) -> bool:
    provider, _ = parse_spec(config.model_spec(spec))
    key = config.ANTHROPIC_API_KEY if provider == "anthropic" else config.OPENROUTER_API_KEY
    return bool(key.strip())


# ── pricing ───────────────────────────────────────────────────────────────────

def _prices() -> dict[str, tuple[float, float]]:
    """Live per-token prices from OpenRouter's public model list (USD per million)."""
    global _price_cache
    if _price_cache is not None:
        return _price_cache
    prices = dict(_STATIC_PRICES)
    try:
        response = httpx.get(_OPENROUTER_MODELS_URL, timeout=20)
        for m in response.json().get("data", []):
            p = m.get("pricing") or {}
            try:
                prices[m["id"]] = (float(p.get("prompt", 0)) * 1e6, float(p.get("completion", 0)) * 1e6)
            except (TypeError, ValueError):
                continue
    except (httpx.HTTPError, ValueError) as e:
        _log(f"price list unavailable, using static prices: {e}")
    _price_cache = prices
    return prices


def openrouter_id(spec: str) -> str:
    """Translate for pricing only; don't upgrade historical model IDs."""
    provider, model = parse_spec(spec)
    if provider == "openrouter":
        return model
    return "anthropic/" + re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", model)


def price_per_million(spec: str) -> tuple[float, float]:
    key = openrouter_id(spec)
    if spec.startswith("anthropic:") and key in _STATIC_PRICES:
        return _STATIC_PRICES[key]
    return _prices().get(key, (0.0, 0.0))


def _cost(spec: str, input_tokens: int, output_tokens: int) -> float:
    if not input_tokens and not output_tokens:
        return 0.0
    pin, pout = price_per_million(spec)
    return (input_tokens * pin + output_tokens * pout) / 1e6


def _error_kind(response: httpx.Response) -> str:
    """Only a known category, never the error text, which may echo the request."""
    try:
        data = response.json()
    except ValueError:
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    message = str(error.get("message") or "").casefold() if isinstance(error, dict) else ""
    if "credit balance" in message or "billing" in message or "insufficient credits" in message:
        return " (out of credits)"
    if "prompt is too long" in message or "context length" in message or "too many tokens" in message:
        return " (context too long)"
    kind = error.get("type") if isinstance(error, dict) else None
    known = {"rate_limit_error", "overloaded_error", "authentication_error", "permission_error",
             "invalid_request_error", "api_error", "not_found_error", "request_too_large"}
    return f" ({kind})" if kind in known else ""


def _json_response(response: httpx.Response, provider: str) -> dict:
    # Error payloads may echo the request. Don't put them in logs or the spend ledger.
    if response.status_code >= 300:
        raise LLMError(f"{provider} HTTP {response.status_code}{_error_kind(response)}")
    try:
        data = response.json()
    except ValueError as exc:
        raise LLMError(f"{provider} returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise LLMError(f"{provider} returned an invalid response")
    return data


def _checked(result: LLMResponse, tools, tool_choice, messages) -> LLMResponse:
    """A partial tool call must never become a runnable command with guessed arguments."""
    if not isinstance(result.content, list) or not all(isinstance(b, dict) for b in result.content):
        raise result.error("Malformed content")
    if any(not isinstance(b.get("text"), str) for b in result.content if b.get("type") == "text"):
        raise result.error("Malformed text block")
    if result.stop_reason == "pause_turn" and result.content:
        return result  # Server tools: the caller resends the entire assistant turn.
    if result.stop_reason not in ("tool_use", "end_turn", "stop_sequence"):
        raise result.error(f"Unfinished response ({result.stop_reason})")
    uses = [b for b in result.content if b.get("type") == "tool_use"]
    choice = tool_choice or {}
    if not uses:
        if result.stop_reason == "tool_use" or choice.get("type") in ("tool", "any"):
            raise result.error("Missing tool call")
        if not result.text:
            raise result.error("Empty reply")
        return result
    if result.stop_reason != "tool_use" or choice.get("type") == "none":
        raise result.error("Unexpected tool call")
    allowed = {t["name"] for t in tools or [] if "input_schema" in t}
    seen = {
        block["id"]
        for message in messages
        if message.get("role") == "assistant" and isinstance(message.get("content"), list)
        for block in message["content"]
        if block.get("type") == "tool_use"
    }
    for use in uses:
        call_id, name = use.get("id"), use.get("name")
        if (
            not isinstance(call_id, str) or not call_id.strip() or call_id in seen
            or not isinstance(name, str) or name not in allowed
            or not isinstance(use.get("input"), dict)
            or (choice.get("type") == "tool" and name != choice.get("name"))
        ):
            raise result.error("Invalid or repeated tool call")
        seen.add(call_id)
    return result


def _replays_result(messages: list[dict], content: list[dict]) -> bool:
    """A fallback may issue a new ID for the exact tool whose result it just received."""
    if len(messages) < 2:
        return False
    previous, latest = messages[-2:]
    if previous["role"] != "assistant" or latest["role"] != "user":
        return False
    if not isinstance(previous["content"], list) or not isinstance(latest["content"], list):
        return False
    completed = {
        b["tool_use_id"] for b in latest["content"] if b.get("type") == "tool_result" and not b.get("is_error")
    }
    return any(
        old["name"] == new["name"] and old["input"] == new["input"]
        for old in previous["content"] if old.get("type") == "tool_use" and old["id"] in completed
        for new in content if new.get("type") == "tool_use"
    )


# ── Anthropic ─────────────────────────────────────────────────────────────────

def _anthropic_headers() -> dict:
    if not config.ANTHROPIC_API_KEY.strip():
        raise LLMError("ANTHROPIC_API_KEY is not set")
    return {
        "x-api-key": config.ANTHROPIC_API_KEY,
        "anthropic-version": "2026-10-21",
        "content-type": "application/json",
    }


def _anthropic_body(model, system, messages, tools, tool_choice, max_tokens, *, voice: bool) -> dict:
    # Keep every Anthropic block, in order, against the original system and tool definitions.
    # Only the other provider's private continuation state must stay out of this request.
    history = []
    for message in messages:
        content = message["content"]
        if message["role"] == "assistant" and isinstance(content, list):
            message = {**message, "content": [b for b in content if b.get("type") != "openrouter_reasoning"]}
        history.append(message)
    # Only a turn that can call another tool has a next round to save on.
    more = bool(tools) and (tool_choice or {}).get("type") != "none"
    if more:
        history = _cache_history(history)
    body: dict = {
        "model": model,
        "system": _system_blocks(system, _MAX_CACHE_BREAKS - more),
        "messages": history,
        # Thinking shares the output limit. Sonnet 5.5 rejects a separate budget_tokens.
        "max_tokens": min(128_000, max_tokens + (512 if voice else 4096)),
        "output_config": {"effort": "medium"},
        "thinking": {"type": "between_tools" if voice else "adaptive"},
    }
    if tools:
        body["tools"] = tools
        if tool_choice:
            # Forced choice is not supported. Check the requested tool locally in _checked.
            choice = "none" if tool_choice["type"] == "none" else "auto"
            body["tool_choice"] = {"type": choice}
            if choice == "auto" and tool_choice.get("disable_parallel_tool_use"):
                body["tool_choice"]["disable_parallel_tool_use"] = True
    return body


def _anthropic_result(spec: str, data: dict, seconds: float) -> LLMResponse:
    """Price cumulative Messages usage once, for both JSON and SSE responses."""
    if data.get("model"):
        spec = f"anthropic:{data['model']}"
    usage = data.get("usage") or {}
    base = int(usage.get("input_tokens") or 0)
    read = int(usage.get("cache_read_input_tokens") or 0)
    creation = usage.get("cache_creation") or {}
    hour = int(creation.get("ephemeral_1h_input_tokens") or 0)
    created = max(int(usage.get("cache_creation_input_tokens") or 0), hour + int(creation.get("ephemeral_5m_input_tokens") or 0))
    tokens_out = int(usage.get("output_tokens") or 0)
    searches = int((usage.get("server_tool_use") or {}).get("web_search_requests") or 0)
    pin, pout = price_per_million(spec)
    # Sonnet 5.5: cache reads 0.05x; 5m / 1h writes 1.25x / 2x. Thinking is already in output.
    billed_input = base + read * 0.05 + (created - hour) * 1.25 + hour * 2
    cost = (billed_input * pin + tokens_out * pout) / 1e6 + searches * 0.01
    reason = data.get("stop_reason") or "end_turn"
    if reason == "refusal" and not data.get("content"):
        category = (data.get("stop_details") or {}).get("category")
        if category not in ("bio", "frontier_llm", "reasoning_extraction"):
            cost = 0.0
    return LLMResponse(
        content=data.get("content") or [],
        stop_reason=reason,
        model=spec,
        input_tokens=base + read + created,
        output_tokens=tokens_out,
        cost_usd=cost,
        seconds=seconds,
    )


def _anthropic(spec, model, system, messages, tools, tool_choice, max_tokens, timeout: float = 120, *, voice=False) -> LLMResponse:
    body = _anthropic_body(model, system, messages, tools, tool_choice, max_tokens, voice=voice)
    started = time.monotonic()
    response = httpx.post(_ANTHROPIC_URL, headers=_anthropic_headers(), json=body, timeout=timeout)
    result = _anthropic_result(spec, _json_response(response, "Anthropic"), time.monotonic() - started)
    return _checked(result, tools, tool_choice, messages)


# ── OpenRouter ────────────────────────────────────────────────────────────────

def _to_openai_messages(system: str, messages: list[dict], model: str = "") -> list[dict]:
    out: list[dict] = [{"role": "system", "content": (system or "").replace(CACHE_BREAK, "\n\n")}]
    for m in messages:
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": m["role"], "content": content})
            continue
        if m["role"] == "assistant":
            text = "\n".join(b.get("text") or "" for b in content if b.get("type") == "text").strip()
            calls = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})},
                }
                for b in content
                if b.get("type") == "tool_use"
            ]
            msg: dict = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
                for b in content:
                    if b.get("type") == "openrouter_reasoning" and b.get("model") == model:
                        msg.update(b["fields"])
            if calls or text:
                out.append(msg)
            continue
        for b in content:
            if b.get("type") == "tool_result":
                result = b.get("content")
                text = result if isinstance(result, str) else json.dumps(result)
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": b["tool_use_id"],
                        "content": f"Tool error: {text}" if b.get("is_error") else text,
                    }
                )
            elif b.get("type") == "text":
                out.append({"role": "user", "content": b.get("text") or ""})
    return out


def _to_openai_tools(tools: list[dict]) -> list[dict]:
    # Server tools (web_search) run on Anthropic. OpenRouter only gets client tools.
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
            },
        }
        for t in tools
        if "input_schema" in t
    ]


def _openrouter(spec, model, system, messages, tools, tool_choice, max_tokens, timeout=180) -> LLMResponse:
    if not config.OPENROUTER_API_KEY.strip():
        raise LLMError("OPENROUTER_API_KEY is not set")
    # Give reasoning headroom without requiring every eligible model to support a
    # reasoning parameter. OpenRouter includes usage and cost without an opt-in.
    body: dict = {
        "model": model,
        "max_tokens": max_tokens + config.OPENROUTER_REASONING_TOKENS,
        "messages": _to_openai_messages(system, messages, model),
        "provider": {"data_collection": config.OPENROUTER_DATA_COLLECTION, "zdr": True, "require_parameters": True},
    }
    client_tools = _to_openai_tools(tools or [])
    if client_tools:
        body["tools"] = client_tools
        if tool_choice:
            kind = tool_choice["type"]
            if kind == "tool":
                body["tool_choice"] = {"type": "function", "function": {"name": tool_choice["name"]}}
            else:
                body["tool_choice"] = "required" if kind == "any" else kind
            if tool_choice.get("disable_parallel_tool_use"):
                body["parallel_tool_calls"] = False
    started = time.monotonic()
    response = httpx.post(
        _OPENROUTER_URL,
        headers={
            "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "X-Title": "Real Estate AI Operator Team",
        },
        json=body,
        timeout=timeout,
    )
    seconds = time.monotonic() - started
    data = _json_response(response, "OpenRouter")
    if data.get("model"):
        spec = f"openrouter:{data['model']}"
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or 0)
    tokens_out = int(usage.get("completion_tokens") or 0)
    cost = usage.get("cost")
    result = LLMResponse(
        content=[],
        stop_reason="end_turn",
        model=spec,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cost_usd=float(cost) if cost is not None else _cost(spec, tokens_in, tokens_out),
        seconds=seconds,
    )
    if not math.isfinite(result.cost_usd) or result.cost_usd < 0:
        raise LLMError("Invalid OpenRouter cost")
    choices = data.get("choices")
    if data.get("error") or not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise result.error("OpenRouter returned no usable choice")
    choice = choices[0]
    msg = choice.get("message") or {}
    if not isinstance(msg, dict) or not isinstance(msg.get("content") or "", str):
        raise result.error("Malformed OpenRouter message")
    finish = choice.get("finish_reason")
    if choice.get("error") or msg.get("refusal") or finish not in (None, "stop", "tool_calls"):
        raise result.error(f"OpenRouter did not finish ({finish})")
    if (msg.get("content") or "").strip():
        result.content.append({"type": "text", "text": msg["content"]})
    if msg.get("tool_calls") or finish == "tool_calls":
        result.stop_reason = "tool_use"
        for call in msg.get("tool_calls") or []:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise result.error("Malformed OpenRouter tool call")
            fn = call["function"]
            try:
                args = json.loads(fn.get("arguments"))
            except (TypeError, ValueError) as exc:
                raise result.error("Malformed OpenRouter tool arguments") from exc
            result.content.append({"type": "tool_use", "id": call.get("id"), "name": fn.get("name"), "input": args})
        # Some models require their own reasoning metadata back after a tool. Never
        # send it to a different model, or send Anthropic signatures to OpenRouter.
        key = "reasoning_details" if msg.get("reasoning_details") else "reasoning"
        if msg.get(key):
            result.content.append({"type": "openrouter_reasoning", "model": model, "fields": {key: msg[key]}})
    return _checked(result, tools, tool_choice, messages)


def complete(
    spec: str,
    *,
    system: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    tool_choice: dict | None = None,
    max_tokens: int = 1200,
    timeout: float = 120,
    voice: bool = False,
) -> LLMResponse:
    spec = config.model_spec(spec)
    provider, model = parse_spec(spec)
    try:
        if provider == "anthropic":
            return _anthropic(spec, model, system, messages, tools, tool_choice, max_tokens, timeout, voice=voice)
        return _openrouter(spec, model, system, messages, tools, tool_choice, max_tokens, timeout)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise LLMError(f"Invalid {provider} response") from exc


def _stream_event(message: dict, event: dict) -> str:
    """Reassemble a Messages SSE response. Return only a visible text fragment."""
    kind = event["type"]
    if kind == "message_start":
        message.update(event["message"])
    elif kind == "message_delta":
        message.update(event.get("delta") or {})
        # Usage is cumulative, not an increment. A final event may update inputs as well.
        message["usage"].update(event.get("usage") or {})
    elif kind == "content_block_start":
        if "_open" in message or event["index"] != len(message["content"]):
            raise LLMError("Out-of-order content block")
        message["_open"] = event["index"]
        block = event["content_block"]
        message["content"].append(block)
        if block["type"] == "text":
            return block.get("text") or ""
    elif kind == "content_block_delta":
        if message.get("_open") != event["index"]:
            raise LLMError("Out-of-order content delta")
        block = message["content"][event["index"]]
        delta = event["delta"]
        if block["type"] == "text" and delta["type"] == "text_delta":
            block["text"] = block.get("text", "") + delta["text"]
            return delta["text"]
        if block["type"] == "thinking" and delta["type"] in ("thinking_delta", "signature_delta"):
            field_name = delta["type"].removesuffix("_delta")
            block[field_name] = block.get(field_name, "") + delta[field_name]
        elif delta["type"] == "input_json_delta":
            block["_partial_json"] = block.get("_partial_json", "") + delta["partial_json"]
        elif delta["type"] == "citations_delta":
            block["citations"] = [*(block.get("citations") or []), delta["citation"]]
    elif kind == "content_block_stop":
        if message.pop("_open", None) != event["index"]:
            raise LLMError("Unexpected end of content block")
    elif kind == "error":
        raise LLMError("Anthropic stream error")
    return ""


async def aiter_text(
    spec: str,
    *,
    system: str,
    messages: list[dict],
    max_tokens: int = 180,
    tools: list[dict] | None = None,
    tool_choice: dict | None = None,
    timeout: float = 60,
    on_response: Callable[[LLMResponse], None] | None = None,
) -> AsyncIterator[str]:
    """Stream speech, returning the complete assistant turn and usage to on_response.

    Tool-free speech starts on the first text delta. With tools, wait for the stop reason
    so a preamble to a lookup is not spoken as its answer. The caller handles tool results.
    """
    spec = config.model_spec(spec)
    provider, model = parse_spec(spec)
    if provider != "anthropic":
        result = await asyncio.to_thread(
            complete, spec, system=system, messages=messages, tools=tools, tool_choice=tool_choice,
            max_tokens=max_tokens, timeout=timeout, voice=True,
        )
    else:
        headers = _anthropic_headers()
        body = _anthropic_body(model, system, messages, tools, tool_choice, max_tokens, voice=True)
        body["stream"] = True
        message: dict = {"content": [], "usage": {}}
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", _ANTHROPIC_URL, headers=headers, json=body) as response:
                    if response.status_code >= 300:
                        raise LLMError(f"Anthropic HTTP {response.status_code}")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        event = json.loads(line[5:])
                        if event["type"] == "message_stop":
                            if "_open" in message or not message.get("stop_reason"):
                                raise LLMError("Incomplete Anthropic message")
                            break
                        text = _stream_event(message, event)
                        if text and not tools:
                            yield text
                    else:
                        raise LLMError("Anthropic stream ended before message_stop")
            for block in message["content"]:
                partial = block.pop("_partial_json", "")
                if partial:
                    block["input"] = json.loads(partial)
        except (LLMError, httpx.HTTPError, ValueError, TypeError, KeyError, IndexError) as exc:
            reason = str(exc) if isinstance(exc, LLMError) else "Incomplete Anthropic stream"
            raise _anthropic_result(spec, message, time.monotonic() - started).error(reason) from exc
        result = _anthropic_result(spec, message, time.monotonic() - started)
        _checked(result, tools, tool_choice, messages)
    if on_response:
        on_response(result)
    if (tools or provider != "anthropic") and result.stop_reason not in ("tool_use", "pause_turn"):
        yield result.text


def complete_with_fallback(specs: list[str], **kwargs) -> LLMResponse:
    """Retry only the model call against the same history. Don't repeat a stale alias or a tool."""
    errors = []
    failed: list[dict] = []
    for spec in dict.fromkeys(config.model_spec(value) for value in specs if value):
        started = time.monotonic()
        try:
            if not available(spec):
                errors.append(f"{spec}: no API key")
                continue
            response = complete(spec, **kwargs)
            if errors and response.stop_reason == "tool_use" and _replays_result(kwargs["messages"], response.content):
                raise response.error("Fallback repeated a completed tool call")
            response.failed = failed + response.failed
            return response
        except (LLMError, httpx.HTTPError) as e:
            reason = str(e) if isinstance(e, LLMError) else type(e).__name__
            _log(f"{spec} failed: {reason}")
            errors.append(f"{spec}: {reason}")
            if isinstance(e, LLMError) and e.failed:
                failed.extend(e.failed)
            else:
                attempt = LLMResponse([], "error", spec, seconds=time.monotonic() - started)
                failed.append(attempt.usage() | {"failed": True, "error": reason})
    raise LLMError("All models failed — " + " | ".join(errors), failed[-1] if failed else None, failed=failed)
