"""Deepgram streaming STT over a WebSocket, fed with the Twilio mu-law frames as they arrive."""
import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlencode

import websockets

from app.config import get_settings

OnFinal = Callable[[str, float, float], Awaitable[None]]  # text, speech_end_audio_s, final_wall_s
OnSpeech = Callable[[str], Awaitable[None]]               # interim text (for barge-in)


class DeepgramStream:
    def __init__(self, on_final: OnFinal, on_interim: OnSpeech | None = None):
        s = get_settings()
        self._key = s.deepgram_api_key
        self.params = {
            "model": s.deepgram_model, "language": s.deepgram_language,
            "encoding": "mulaw", "sample_rate": 8000, "channels": 1,
            "interim_results": "true", "endpointing": 300, "utterance_end_ms": 1000,
            "vad_events": "true", "smart_format": "true", "punctuate": "true",
        }
        self.on_final, self.on_interim = on_final, on_interim
        self._ws = None
        self._reader: asyncio.Task | None = None
        self._buf: list[str] = []
        self._last_end = 0.0

    async def start(self):
        if not self._key:
            raise RuntimeError("DEEPGRAM_API_KEY is not set")
        url = "wss://api.deepgram.com/v1/listen?" + urlencode(self.params)
        self._ws = await websockets.connect(url, additional_headers={"Authorization": f"Token {self._key}"})
        self._reader = asyncio.create_task(self._read())

    async def send(self, audio: bytes):
        if self._ws is not None:
            await self._ws.send(audio)

    async def close(self):
        if self._ws is None:
            return
        try:
            await self._ws.send(json.dumps({"type": "CloseStream"}))
            if self._reader:
                await asyncio.wait_for(self._reader, timeout=3)
        except Exception:
            pass
        finally:
            await self._ws.close()
            self._ws = None

    async def _flush(self):
        text = " ".join(t for t in self._buf if t).strip()
        self._buf.clear()
        if text:
            await self.on_final(text, self._last_end, time.time())

    async def _read(self):
        async for raw in self._ws:
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "Results":
                alt = msg["channel"]["alternatives"][0]
                text = alt.get("transcript", "")
                if msg.get("is_final"):
                    if text:
                        self._buf.append(text)
                        words = alt.get("words") or []
                        if words:
                            self._last_end = words[-1]["end"]
                    if msg.get("speech_final"):
                        await self._flush()
                elif text and self.on_interim:
                    await self.on_interim(text)
            elif kind == "UtteranceEnd":
                await self._flush()


async def transcribe_file(audio: bytes, language: str | None = None) -> str:
    """Prerecorded transcription of a mu-law clip (used by tests and the audio report)."""
    import httpx
    s = get_settings()
    params = {"model": s.deepgram_model, "language": language or s.deepgram_language,
              "encoding": "mulaw", "sample_rate": 8000, "smart_format": "true"}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post("https://api.deepgram.com/v1/listen", params=params, content=audio,
                         headers={"Authorization": f"Token {s.deepgram_api_key}", "Content-Type": "audio/mulaw"})
        r.raise_for_status()
        return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
