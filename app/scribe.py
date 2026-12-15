"""Live speech-to-text. Audio in, words out, while the person is still talking.

Discord and a later phone call both push PCM here. A commit waits the same
length of quiet as the ear, so a breath does not become a reply. A batch file
is the fallback when this socket is down.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os

from .ear import TURN_SILENCE

URL = (
    "wss://api.elevenlabs.io/v1/speech-to-text/realtime"
    "?model_id=scribe_v3_live"
    "&audio_format=pcm_48000"
    "&commit_strategy=vad"
    f"&vad_silence_threshold_secs={TURN_SILENCE}"
    "&num_channels=2"
)


class Scribe:
    def __init__(self) -> None:
        self.partial = ""
        self.turn_p = 0.0
        self.turns: asyncio.Queue[str] = asyncio.Queue()
        self._ws = None
        self._task: asyncio.Task | None = None

    async def open(self) -> None:
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not key or self._ws is not None:
            return
        import websockets

        try:
            self._ws = await websockets.connect(
                URL, additional_headers={"xi-api-key": key}, open_timeout=10, max_size=2**22
            )
        except TypeError:
            self._ws = await websockets.connect(
                URL, extra_headers={"xi-api-key": key}, open_timeout=10, max_size=2**22
            )
        self._task = asyncio.create_task(self._read())
        print("[scribe] live ear connected", flush=True)

    async def send(self, pcm: bytes) -> None:
        if self._ws is None or not pcm:
            return
        message = {
            "message_type": "input_audio_chunk",
            "audio_base_64": base64.b64encode(pcm).decode(),
            "commit": False,
            "sample_rate": 48000,
        }
        try:
            await self._ws.send(json.dumps(message))
        except Exception as exc:
            print(f"[scribe] send failed: {type(exc).__name__}", flush=True)
            self._ws = None

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = msg.get("message_type") or ""
                if kind == "partial_transcript":
                    self.partial = str(msg.get("text") or "")
                    try:
                        self.turn_p = float(msg.get("turn_probability") or 0)
                    except (TypeError, ValueError):
                        self.turn_p = 0.0
                elif kind == "committed_transcript":
                    text = str(msg.get("text") or "").strip()
                    self.partial = ""
                    self.turn_p = 0.0
                    if text:
                        await self.turns.put(text)
                elif "error" in kind:
                    detail = msg.get("error") or msg.get("message") or ""
                    print(f"[scribe] {kind}: {str(detail)[:180]}", flush=True)
        except Exception as exc:
            print(f"[scribe] closed: {type(exc).__name__}", flush=True)
        finally:
            self._ws = None
