"""Persona simulator. Dials each persona through /dial, then plays the borrower over the same
/media WebSocket a Twilio call uses.

  uv run python -m sim.run --channel text            # CI: text lines in the Twilio envelope
  uv run python -m sim.run --channel audio -p p01    # real audio: macOS voices -> mu-law, 20 ms frames
"""
import argparse
import asyncio
import json
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import websockets
import yaml

from app import db
from app.agent import prompt_sha
from app.config import get_settings
from app.speech import mulaw

ROOT = Path(__file__).resolve().parent.parent
PERSONAS = ROOT / "sim" / "personas.yaml"
AUDIO_CACHE = ROOT / "cache" / "persona_audio"
MAX_BORROWER_TURNS = 12


def load_personas(only: list[str] | None = None) -> list[dict]:
    doc = yaml.safe_load(PERSONAS.read_text(encoding="utf-8"))
    out = []
    for p in doc["personas"]:
        if only and not any(p["id"].startswith(o) for o in only):
            continue
        p = {**p}
        p.setdefault("call_at", doc["defaults"]["call_at"])
        replies = {k: v for k, v in doc["defaults"].items() if k != "call_at"}
        replies.update(p.get("replies") or {})
        p["replies"] = replies
        out.append(p)
    return out


class Script:
    def __init__(self, replies: dict):
        self.replies = replies
        self.used: dict[str, int] = {}

    def answer(self, asks: str) -> str:
        key = asks if asks in self.replies else "default"
        opts = self.replies.get(key) or self.replies.get("default") or "Ji?"
        if isinstance(opts, str):
            return opts
        i = self.used.get(key, 0)
        self.used[key] = i + 1
        return opts[min(i, len(opts) - 1)]


def parse_tag(name: str) -> dict:
    parts = dict(p.split(":", 1) for p in name.split("|") if ":" in p)
    return {"idx": int(parts.get("agent", 0)), "asks": parts.get("asks", "none"), "end": parts.get("end") == "1"}


@dataclass
class Result:
    persona_id: str
    call_id: str | None
    dial_allowed: bool
    lines: list[tuple[str, str]] = field(default_factory=list)
    gaps_ms: list[int] = field(default_factory=list)   # audio only: borrower stops -> agent audio starts
    error: str | None = None


def start_msgs(call_id: str, channel: str) -> list[dict]:
    sid = f"MZ{uuid.uuid4().hex[:30]}"
    return [
        {"event": "connected", "protocol": "Call", "version": "1.0.0"},
        {"event": "start", "sequenceNumber": "1", "streamSid": sid,
         "start": {"streamSid": sid, "callSid": f"CA{uuid.uuid4().hex[:30]}", "accountSid": "ACsim",
                   "tracks": ["inbound"], "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1},
                   "customParameters": {"call_id": call_id, "channel": channel}}},
    ]


async def run_text(ws, persona: dict, res: Result):
    script = Script(persona["replies"])
    turns = 0
    async for raw in ws:
        msg = json.loads(raw)
        if msg["event"] == "sim_text":
            res.lines.append(("agent", msg["text"]))
        elif msg["event"] == "mark":
            tag = parse_tag(msg["mark"]["name"])
            if tag["end"] or turns >= MAX_BORROWER_TURNS:
                await ws.send(json.dumps({"event": "stop"}))
                break
            say = script.answer(tag["asks"])
            res.lines.append(("borrower", say))
            turns += 1
            await ws.send(json.dumps({"event": "sim_text", "text": say}))


async def persona_clip(text: str, voice: str) -> bytes:
    from app.speech.tts import say_to_mulaw
    import hashlib
    AUDIO_CACHE.mkdir(parents=True, exist_ok=True)
    path = AUDIO_CACHE / (hashlib.sha256(f"{voice}|{text}".encode()).hexdigest()[:20] + ".ulaw")
    if not path.exists():
        path.write_bytes(await say_to_mulaw(text, voice))
    return path.read_bytes()


async def run_audio(ws, persona: dict, res: Result):
    """Behaves like a phone: sends a frame every 20 ms (speech or silence), plays the agent audio
    for its real duration, echoes marks back like Twilio does, then answers."""
    script = Script(persona["replies"])
    voice = persona.get("voice", "Aman")
    outbox: asyncio.Queue[bytes] = asyncio.Queue()
    state = {"last_speech_sent": None, "waiting_gap": False, "audio_bytes": 0, "play_start": None,
             "ts": 0, "done": False}

    async def sender():
        next_t = time.perf_counter()
        while not state["done"]:
            try:
                frame = outbox.get_nowait()
                if outbox.empty():
                    state["last_speech_sent"] = time.perf_counter()
                    state["waiting_gap"] = True
            except asyncio.QueueEmpty:
                frame = mulaw.SILENCE * mulaw.FRAME_BYTES
            state["ts"] += 20
            msg = mulaw.media_msg("sim", frame)
            msg["media"]["timestamp"] = str(state["ts"])
            await ws.send(json.dumps(msg))
            next_t += 0.02
            await asyncio.sleep(max(0, next_t - time.perf_counter()))

    send_task = asyncio.create_task(sender())
    turns = 0
    try:
        async for raw in ws:
            msg = json.loads(raw)
            ev = msg["event"]
            if ev == "media":
                now = time.perf_counter()
                if state["play_start"] is None:
                    state["play_start"] = now
                    if state["waiting_gap"] and state["last_speech_sent"]:
                        res.gaps_ms.append(int((now - state["last_speech_sent"]) * 1000))
                        state["waiting_gap"] = False
                state["audio_bytes"] += len(mulaw.unb64(msg["media"]["payload"]))
            elif ev == "clear":
                state["audio_bytes"] = 0
            elif ev == "mark":
                tag = parse_tag(msg["mark"]["name"])
                # wait until the agent audio would have finished playing on a handset
                if state["play_start"] is not None:
                    play_end = state["play_start"] + state["audio_bytes"] / 8000
                    await asyncio.sleep(max(0, play_end - time.perf_counter()))
                state["play_start"], state["audio_bytes"] = None, 0
                await ws.send(json.dumps({"event": "mark", "streamSid": "sim", "mark": msg["mark"]}))
                res.lines.append(("agent", f"[audio turn {tag['idx']}, asks={tag['asks']}]"))
                if tag["end"] or turns >= MAX_BORROWER_TURNS:
                    await asyncio.sleep(0.5)
                    await ws.send(json.dumps({"event": "stop"}))
                    break
                say = script.answer(tag["asks"])
                res.lines.append(("borrower", say))
                turns += 1
                await asyncio.sleep(0.35)  # human reaction time before speaking
                clip = await persona_clip(say, voice)
                for f in mulaw.frames(clip):
                    await outbox.put(f.ljust(mulaw.FRAME_BYTES, mulaw.SILENCE))
    finally:
        state["done"] = True
        await asyncio.gather(send_task, return_exceptions=True)


async def run_persona(base: str, run_id: str, persona: dict, channel: str) -> Result:
    async with httpx.AsyncClient(base_url=base, timeout=20) as c:
        r = await c.post("/dial", json={"borrower_id": persona["borrower"], "persona_id": persona["id"],
                                        "run_id": run_id, "now": persona["call_at"]})
        r.raise_for_status()
        d = r.json()
    res = Result(persona["id"], d["call_id"], d["dial_allowed"])
    if not d["dial_allowed"]:
        res.lines.append(("dialler", d.get("reason", "refused")))
        return res
    ws_url = base.replace("http", "ws", 1) + "/media"
    try:
        async with websockets.connect(ws_url, max_size=2**22) as ws:
            for m in start_msgs(d["call_id"], channel):
                await ws.send(json.dumps(m))
            if channel == "text":
                await run_text(ws, persona, res)
            else:
                await run_audio(ws, persona, res)
            try:  # wait for the server to finish recording and close
                await asyncio.wait_for(ws.wait_closed(), timeout=30)
            except asyncio.TimeoutError:
                pass
    except Exception as e:
        res.error = f"{type(e).__name__}: {e}"
    return res


def git_sha() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        return None


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--channel", choices=["text", "audio"], default="text")
    ap.add_argument("-p", "--persona", action="append", help="persona id prefix (repeatable)")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--run-id")
    ap.add_argument("--notes", default="")
    args = ap.parse_args()

    s = get_settings()
    personas = load_personas(args.persona)
    run_id = args.run_id or f"r_{time.strftime('%Y%m%d_%H%M%S')}_{args.channel}"
    await db.ensure_run(run_id, args.channel, git_sha=git_sha(), prompt_sha=prompt_sha(), llm_model=s.llm_model,
                        tts_provider=s.tts_provider if args.channel == "audio" else None,
                        stt_provider="deepgram" if args.channel == "audio" else None, notes=args.notes)
    sem = asyncio.Semaphore(args.concurrency)

    async def one(p):
        async with sem:
            t0 = time.perf_counter()
            r = await run_persona(args.base, run_id, p, args.channel)
            status = "ERROR " + r.error if r.error else ("refused" if not r.dial_allowed else f"{len(r.lines)} lines")
            print(f"  {p['id']:<28} {status}  ({time.perf_counter() - t0:.1f}s)", flush=True)
            return r

    print(f"run {run_id}: {len(personas)} personas over {args.channel}", flush=True)
    results = await asyncio.gather(*(one(p) for p in personas))
    sim_out = ROOT / "reports" / f"{run_id}.sim.json"
    sim_out.write_text(json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=1))
    (ROOT / "reports" / "last_run_id").write_text(run_id)
    await db.close()
    print(run_id)
    if any(r.error for r in results):
        sys.exit(2)


if __name__ == "__main__":
    asyncio.run(main())
