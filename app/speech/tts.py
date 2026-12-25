"""TTS to 8 kHz mu-law. ElevenLabs streaming (default) or macOS `say` (free, local only)."""
import asyncio
import hashlib
import tempfile
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from app.config import get_settings

CACHE = Path(__file__).resolve().parents[2] / "cache" / "tts"


class ElevenLabsTTS:
    name = "elevenlabs"

    def __init__(self):
        s = get_settings()
        self._key, self.voice, self.model = s.elevenlabs_api_key, s.elevenlabs_voice_id, s.elevenlabs_model
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20, connect=5))

    async def _voice(self) -> str:
        if not self.voice:
            r = await self._client.get("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": self._key})
            r.raise_for_status()
            voices = r.json()["voices"]
            pick = next((v for v in voices if "indian" in str(v.get("labels", {})).lower()), voices[0])
            self.voice = pick["voice_id"]
        return self.voice

    async def stream(self, text: str, lang: str) -> AsyncIterator[bytes]:
        if not self._key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set")
        voice = await self._voice()
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream"
        body = {"text": text, "model_id": self.model}
        if lang == "hi":  # Devanagari text; Latin Hinglish reads better without a language hint
            body["language_code"] = "hi"
        async with self._client.stream("POST", url, params={"output_format": "ulaw_8000"}, json=body,
                                       headers={"xi-api-key": self._key}) as r:
            if r.status_code != 200:
                raise RuntimeError(f"elevenlabs http {r.status_code}: {(await r.aread())[:200]!r}")
            async for chunk in r.aiter_bytes():
                if chunk:
                    yield chunk


class SayTTS:
    """macOS `say` + ffmpeg. Free and offline; slower and more robotic than ElevenLabs."""
    name = "say"

    def __init__(self, voice: str | None = None):
        self.voice = voice or get_settings().say_voice

    async def stream(self, text: str, lang: str) -> AsyncIterator[bytes]:
        yield await say_to_mulaw(text, self.voice)


async def say_to_mulaw(text: str, voice: str) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        aiff = Path(d) / "x.aiff"
        p = await asyncio.create_subprocess_exec("say", "-v", voice, "-o", str(aiff), text)
        await p.wait()
        p = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-i", str(aiff), "-ar", "8000", "-ac", "1", "-f", "mulaw", "-",
            stdout=asyncio.subprocess.PIPE)
        out, _ = await p.communicate()
        return out


class CachedTTS:
    """Replays identical lines from disk (saves free-tier credits). Callers see `last_cached`."""

    def __init__(self, inner):
        self.inner, self.name = inner, inner.name
        self.last_cached = False
        CACHE.mkdir(parents=True, exist_ok=True)

    async def stream(self, text: str, lang: str) -> AsyncIterator[bytes]:
        key = hashlib.sha256(f"{self.name}|{getattr(self.inner, 'voice', '')}|{text}".encode()).hexdigest()[:24]
        path = CACHE / f"{key}.ulaw"
        if path.exists():
            self.last_cached = True
            data = path.read_bytes()
            for i in range(0, len(data), 1600):
                yield data[i:i + 1600]
            return
        self.last_cached = False
        buf = bytearray()
        async for chunk in self.inner.stream(text, lang):
            buf.extend(chunk)
            yield chunk
        path.write_bytes(bytes(buf))


def make_tts():
    s = get_settings()
    inner = SayTTS() if s.tts_provider == "say" else ElevenLabsTTS()
    return CachedTTS(inner)


async def first_byte_ms(gen: AsyncIterator[bytes]) -> tuple[float, AsyncIterator[bytes]]:
    t0 = time.perf_counter()
    first = await gen.__anext__()
    ms = (time.perf_counter() - t0) * 1000

    async def rest():
        yield first
        async for c in gen:
            yield c
    return ms, rest()
