"""One call interface for every model the team uses.

Model specs (see reference/models.md):
  anthropic:<id>     Anthropic API directly, ANTHROPIC_API_KEY  (e.g. anthropic:claude-sonnet-4-6)
  openrouter:<id>    OpenRouter, OPENROUTER_API_KEY            (e.g. openrouter:openai/gpt-6-luna)

Messages and tools are always in Anthropic's shape; OpenRouter calls are translated
to and from its OpenAI-compatible format. Every response carries token counts and USD cost.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass, field

import httpx

from . import config

_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
_OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"

# USD per million tokens (input, output). Used only when the live OpenRouter price list is unreachable.
_STATIC_PRICES = {
    "anthropic/claude-sonnet-4.6": (3.0, 15.0),
    "anthropic/claude-sonnet-5.5": (2.0, 10.0),
    "anthropic/claude-haiku-5.5": (0.10, 0.50),
    "anthropic/claude-opus-5.5": (4.0, 20.0),
}

_price_cache: dict[str, tuple[float, float]] | None = None


class LLMError(RuntimeError):
    def __init__(self, message: str, usage: dict | None = None):
        super().__init__(message)
        self.usage = usage  # set when the call was billed but unusable (e.g. empty reply)


@dataclass
class LLMResponse:
    content: list[dict]  # Anthropic-style blocks: {"type": "text"} / {"type": "tool_use"}
    stop_reason: str  # "tool_use" or "end_turn"
    model: str  # the spec that answered
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    failed: list[dict] = field(default_factory=list)  # billed calls to earlier models in the chain

    def usage(self) -> dict:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 6),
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
    provider, _ = parse_spec(spec)
    key = config.ANTHROPIC_API_KEY if provider == "anthropic" else config.OPENROUTER_API_KEY
    return bool(key)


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
    """anthropic:claude-sonnet-4-6 → anthropic/claude-sonnet-4.6 (OpenRouter's id for the same model)."""
    provider, model = parse_spec(spec)
    if provider == "openrouter":
        return model
    return "anthropic/" + re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", model)


def price_per_million(spec: str) -> tuple[float, float]:
    return _prices().get(openrouter_id(spec), (0.0, 0.0))


def _cost(spec: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = price_per_million(spec)
    return (input_tokens * pin + output_tokens * pout) / 1e6


# ── Anthropic ─────────────────────────────────────────────────────────────────

def _anthropic(spec, model, system, messages, tools, tool_choice, max_tokens, timeout: float = 120) -> LLMResponse:
    if not config.ANTHROPIC_API_KEY:
        raise LLMError("ANTHROPIC_API_KEY is not set")
    body: dict = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
    if tools:
        body["tools"] = tools
        if tool_choice:
            body["tool_choice"] = tool_choice
    started = time.monotonic()
    response = httpx.post(
        _ANTHROPIC_URL,
        headers={
            "x-api-key": config.ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json=body,
        timeout=timeout,
    )
    seconds = time.monotonic() - started
    if response.status_code >= 300:
        raise LLMError(f"Anthropic {response.status_code}: {response.text[:400]}")
    data = response.json()
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0) + int(
        usage.get("cache_creation_input_tokens") or 0
    )
    tokens_out = int(usage.get("output_tokens") or 0)
    reason = data.get("stop_reason") or "end_turn"
    if reason not in ("tool_use", "pause_turn"):
        reason = "end_turn"
    return LLMResponse(
        content=data.get("content") or [],
        stop_reason=reason,
        model=spec,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cost_usd=_cost(spec, tokens_in, tokens_out),
        seconds=seconds,
    )


# ── OpenRouter ────────────────────────────────────────────────────────────────

def _to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}]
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
            out.append(msg)
            continue
        for b in content:
            if b.get("type") == "tool_result":
                result = b.get("content")
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": b["tool_use_id"],
                        "content": result if isinstance(result, str) else json.dumps(result),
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


def _openrouter(spec, model, system, messages, tools, tool_choice, max_tokens) -> LLMResponse:
    if not config.OPENROUTER_API_KEY:
        raise LLMError("OPENROUTER_API_KEY is not set")
    # Reasoning models spend output tokens thinking before they answer; give thinking its own
    # budget so it can't eat the reply. Non-reasoning models ignore the `reasoning` field.
    body: dict = {
        "model": model,
        "max_tokens": max_tokens + config.OPENROUTER_REASONING_TOKENS,
        "reasoning": {"max_tokens": config.OPENROUTER_REASONING_TOKENS},
        "messages": _to_openai_messages(system, messages),
        "usage": {"include": True},
        # Only providers that don't store or train on prompts (config.OPENROUTER_DATA_COLLECTION).
        # If none serves the model, OpenRouter refuses and the skill's fallback model answers.
        "provider": {"data_collection": config.OPENROUTER_DATA_COLLECTION},
    }
    if tools:
        body["tools"] = _to_openai_tools(tools)
        if tool_choice and tool_choice.get("type") == "none":
            body["tool_choice"] = "none"
    started = time.monotonic()
    response = httpx.post(
        _OPENROUTER_URL,
        headers={
            "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "X-Title": "Real Estate AI Operator Team",
        },
        json=body,
        timeout=180,
    )
    seconds = time.monotonic() - started
    if response.status_code >= 300:
        raise LLMError(f"OpenRouter {response.status_code}: {response.text[:400]}")
    data = response.json()
    if data.get("error"):
        raise LLMError(f"OpenRouter error: {str(data['error'])[:400]}")
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("OpenRouter returned no choices")
    msg = choices[0].get("message") or {}
    content: list[dict] = []
    if (msg.get("content") or "").strip():
        content.append({"type": "text", "text": msg["content"]})
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        content.append({"type": "tool_use", "id": call.get("id"), "name": fn.get("name"), "input": args})
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or 0)
    tokens_out = int(usage.get("completion_tokens") or 0)
    cost = usage.get("cost")
    result = LLMResponse(
        content=content,
        stop_reason="tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn",
        model=spec,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cost_usd=float(cost) if cost is not None else _cost(spec, tokens_in, tokens_out),
        seconds=seconds,
    )
    if not content:
        failed = result.usage() | {"failed": True}
        raise LLMError(f"{spec} returned an empty reply (finish={choices[0].get('finish_reason')})", failed)
    return result


def complete(
    spec: str,
    *,
    system: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    tool_choice: dict | None = None,
    max_tokens: int = 1200,
    timeout: float = 120,
) -> LLMResponse:
    provider, model = parse_spec(spec)
    if provider == "anthropic":
        return _anthropic(spec, model, system, messages, tools, tool_choice, max_tokens, timeout)
    return _openrouter(spec, model, system, messages, tools, tool_choice, max_tokens)


async def aiter_text(spec: str, *, system: str, messages: list[dict], max_tokens: int = 180):
    """Spoken replies. Yields text as the model writes it, so the mouth can start on the first sentence."""
    provider, model = parse_spec(spec)
    if provider != "anthropic":
        response = await asyncio.to_thread(
            complete, spec, system=system, messages=messages, max_tokens=max_tokens
        )
        text = "\n".join(b.get("text") or "" for b in response.content if b.get("type") == "text").strip()
        if text:
            yield text
        return
    if not config.ANTHROPIC_API_KEY:
        raise LLMError("ANTHROPIC_API_KEY is not set")
    body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages, "stream": True}
    async with httpx.AsyncClient(timeout=60) as client:
        async with client.stream(
            "POST",
            _ANTHROPIC_URL,
            headers={
                "x-api-key": config.ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
        ) as response:
            if response.status_code >= 300:
                detail = (await response.aread())[:200]
                raise LLMError(f"Anthropic {response.status_code}: {detail.decode(errors='replace')}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "content_block_delta":
                    delta = event.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield delta["text"]
                elif event.get("type") == "error":
                    err = event.get("error") or {}
                    raise LLMError(str(err.get("message") or "stream error")[:200])


def complete_with_fallback(specs: list[str], **kwargs) -> LLMResponse:
    """Try each spec in order; skip ones without a key. The last spec is normally the Anthropic default."""
    errors = []
    failed: list[dict] = []
    for spec in specs:
        if not available(spec):
            errors.append(f"{spec}: no API key")
            continue
        try:
            response = complete(spec, **kwargs)
            response.failed = failed
            return response
        except (LLMError, httpx.HTTPError) as e:
            _log(f"{spec} failed, falling back: {e}")
            errors.append(f"{spec}: {e}")
            if isinstance(e, LLMError) and e.usage:
                failed.append(e.usage)
            else:
                failed.append({"model": spec, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0,
                               "seconds": 0.0, "failed": True, "error": str(e)[:200]})
    raise LLMError("All models failed — " + " | ".join(errors))
