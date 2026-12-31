"""One live Scribe session per bounded piece of a single speaker's turn.

Committed events have no client utterance ID. A manual commit and a fresh
socket per piece keep delayed events out of the next question, even on retry.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from collections.abc import AsyncIterable
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from . import registry
from .ear import BYTES_PER_SECOND, RATE

log = logging.getLogger(__name__)
COMMIT_TIMEOUT = 0.9

# Bias the ear toward the product. Without this it has written "soul wheelchair" for Sold Properties.
_KEYTERMS = (
    "DataSift",
    "SiftMap",
    "SiftLine",
    "Sold Properties",
    "Market Finder",
    "Doors to Deal",
    "skip trace",
    "investor transactions",
)
# Scribe's realtime limits on keyterms.
_MAX_TERMS, _MAX_TERM = 50, 50


def keyterms() -> list[str]:
    """The product words, then everyone on the team."""
    team = [" ".join(str(a.label).split()) for a in registry.roster().values()]
    return list(dict.fromkeys([*_KEYTERMS, *(n for n in team if 0 < len(n) <= _MAX_TERM)]))[:_MAX_TERMS]


def scribe_url() -> str:
    params = [
        ("model_id", "scribe_v3_live"),
        ("audio_format", "pcm_48000"),
        ("commit_strategy", "manual"),
        ("num_channels", "2"),
    ]
    params.extend(("keyterms", term) for term in keyterms())
    return "wss://api.elevenlabs.io/v1/speech-to-text/realtime?" + urlencode(params)


URL = scribe_url()


class Scribe:
    def __init__(self) -> None:
        self.partial = ""
        self.turn_p = 0.0
        self._ws = None
        self._reader: asyncio.Task[str] | None = None
        self._committing = False

    async def _connect(self):
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not key:
            return None
        return await connect(
            URL,
            additional_headers={"xi-api-key": key},
            open_timeout=2,
            close_timeout=0.5,
            max_size=2**17,
            max_queue=8,
            compression=None,
        )

    async def transcribe(self, audio: AsyncIterable[bytes]) -> str:
        """Stream a replayable piece. Retry a dropped socket once, before commit only."""
        for attempt in range(2):
            self._committing = False
            try:
                self._ws = await self._connect()
                if self._ws is None:
                    return ""
                self._reader = asyncio.create_task(self._read())
                sent = 0
                async for pcm in audio:
                    if self._reader.done():
                        return self._reader.result()
                    await self._send(pcm)
                    sent += len(pcm)
                    # A backlog may be ready all at once; send() needn't yield.
                    await asyncio.sleep(0)
                # The first two seconds start Scribe processing, even for "stop".
                if sent < 2 * BYTES_PER_SECOND:
                    await self._send(bytes(2 * BYTES_PER_SECOND - sent))
                if self._reader.done():
                    return self._reader.result()
                self._committing = True
                await self._send(b"", commit=True)
                async with asyncio.timeout(COMMIT_TIMEOUT):
                    return await self._reader
            except (ConnectionClosed, OSError):
                if attempt or self._committing or self._ws is None:
                    raise
                log.info("Scribe disconnected before commit; reconnecting")
            finally:
                await self.close()
            await asyncio.sleep(0.2)
        return ""

    async def _send(self, pcm: bytes, *, commit: bool = False) -> None:
        message = {
            "message_type": "input_audio_chunk",
            "audio_base_64": base64.b64encode(pcm).decode(),
            "commit": commit,
            "sample_rate": RATE,
        }
        async with asyncio.timeout(1):
            await self._ws.send(json.dumps(message))

    async def _read(self) -> str:
        async for raw in self._ws:
            msg = json.loads(raw)
            kind = msg.get("message_type") or ""
            if kind == "partial_transcript":
                self.partial = str(msg.get("text") or "")
                try:
                    self.turn_p = float(msg.get("turn_probability") or 0)
                except (TypeError, ValueError):
                    self.turn_p = 0.0
            elif kind == "committed_transcript":
                if not self._committing:
                    # An unexpected early commit cannot cover the full piece.
                    raise ValueError("Unexpected Scribe commit")
                return str(msg.get("text") or "").strip()
            elif kind == "keyterms_update_rejected":
                log.warning("Scribe rejected keyterms")
            elif "error" in msg or kind.endswith("error"):
                raise ValueError("Scribe rejected the stream")
        raise ConnectionError("Scribe stream ended before commit")

    async def close(self) -> None:
        self.partial = ""
        self.turn_p = 0.0
        pending = []
        if self._reader is not None:
            self._reader.cancel()
            pending.append(self._reader)
            self._reader = None
        if self._ws is not None:
            pending.append(self._ws.close())
            self._ws = None
        if pending:
            # Leaving the room can race the post-commit close handshake.
            closing = asyncio.gather(*pending, return_exceptions=True)
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError:
                await closing
                raise
