"""FastAPI app: dialer, Twilio Media Streams WebSocket, and the call loop.

One endpoint, /media, speaks the Twilio Media Streams protocol. A real Twilio call and the
persona simulator both connect here. The `channel` custom parameter picks the I/O:
  audio: mu-law frames in -> Deepgram streaming STT -> agent -> ElevenLabs (or say) -> mu-law out
  text:  same protocol envelope, but borrower and agent lines travel as text (CI, no audio cost)
"""
import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from xml.sax.saxutils import quoteattr

import httpx
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app import borrowers, crm_client, db, policy
from app.agent import AgentReply, CallSession, prompt_sha
from app.config import get_settings
from app.llm import LLMError, OpenAICompatLLM
from app.speech import mulaw
from app.speech.stt import DeepgramStream
from app.speech.tts import make_tts

log = logging.getLogger("agent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

PENDING: dict[str, dict] = {}   # call_id -> dial context, consumed when the stream starts


@asynccontextmanager
async def lifespan(_: FastAPI):
    app.state.llm = OpenAICompatLLM()
    yield
    await db.close()


app = FastAPI(title="collections-qa agent", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"ok": True, "prompt_sha": prompt_sha(), "model": app.state.llm.model}


# ---------------------------------------------------------------------------- dialer
class DialRequest(BaseModel):
    borrower_id: str
    persona_id: str | None = None
    run_id: str | None = None
    now: datetime | None = None      # simulated clock (persona suite); real calls use the wall clock
    place_call: bool = False         # true: ring the borrower's phone through Twilio
    to: str | None = None            # override number for a real test call (must be verified on trial)


@app.post("/dial")
async def dial(req: DialRequest):
    try:
        borrower = borrowers.get(req.borrower_id)
    except KeyError:
        raise HTTPException(404, "unknown borrower")
    now = req.now or datetime.now(policy.IST)
    call_id = f"c_{uuid.uuid4().hex[:12]}"
    allowed = policy.in_call_window(now)
    await db.insert_call(call_id, req.run_id, req.persona_id, borrower.id, now, allowed,
                         None if allowed else "not_dialled")
    if not allowed:
        start, end = policy.window()
        return {"call_id": call_id, "dial_allowed": False,
                "reason": f"{now.astimezone(policy.IST):%H:%M} IST is outside {start:%H:%M}-{end:%H:%M}"}
    PENDING[call_id] = {"borrower_id": borrower.id, "now": now, "run_id": req.run_id}
    if req.place_call:
        await _twilio_call(call_id, req.to or borrower.phone)
    return {"call_id": call_id, "dial_allowed": True}


async def _twilio_call(call_id: str, to: str):
    s = get_settings()
    if not (s.twilio_account_sid and s.twilio_auth_token and s.twilio_from_number and s.public_base_url):
        raise HTTPException(400, "Twilio settings missing")
    ws_url = s.public_base_url.replace("https://", "wss://").rstrip("/") + "/media"
    twiml = (f"<Response><Connect><Stream url={quoteattr(ws_url)}>"
             f"<Parameter name=\"call_id\" value={quoteattr(call_id)}/>"
             f"<Parameter name=\"channel\" value=\"audio\"/></Stream></Connect></Response>")
    async with httpx.AsyncClient(timeout=10, auth=(s.twilio_account_sid, s.twilio_auth_token)) as c:
        r = await c.post(f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Calls.json",
                         data={"To": to, "From": s.twilio_from_number, "Twiml": twiml})
    if r.status_code >= 300:
        raise HTTPException(502, f"twilio {r.status_code}: {r.json().get('message')}")


# ---------------------------------------------------------------------------- media stream
@app.websocket("/media")
async def media(ws: WebSocket):
    await ws.accept()
    start = None
    while start is None:
        msg = json.loads(await ws.receive_text())
        if msg.get("event") == "start":
            start = msg
    stream_sid = start.get("streamSid") or start["start"].get("streamSid", "sim")
    params = start["start"].get("customParameters") or {}
    call_id = params.get("call_id", "")
    ctx = PENDING.pop(call_id, None)
    if ctx is None:
        await ws.close(code=4404, reason="unknown or already used call_id")
        return
    if not policy.in_call_window(ctx["now"]):   # second check, in case the stream outlives the dial
        await ws.close(code=4403, reason="outside calling window")
        return
    session = CallSession(call_id, borrowers.get(ctx["borrower_id"]), ctx["now"], app.state.llm)
    rec = Recorder()
    channel = params.get("channel", "audio")
    error = None
    try:
        if channel == "text":
            await _text_loop(ws, stream_sid, session, rec)
        else:
            await _audio_loop(ws, stream_sid, session, rec)
    except WebSocketDisconnect:
        pass
    except LLMError as e:
        error = f"llm: {e}"
        log.error("call %s: %s", call_id, error)
    except Exception as e:  # keep the record even when a provider fails mid-call
        error = f"{type(e).__name__}: {e}"
        log.exception("call %s failed", call_id)
    outcome = session.outcome().model_dump(mode="json")
    await db.finish_call(call_id, outcome, rec.turns, error)
    await crm_client.post_outcome(outcome)
    try:
        await ws.close()
    except Exception:
        pass


class Recorder:
    def __init__(self):
        self.turns: list[dict] = []

    def borrower(self, text: str, **timing):
        self.turns.append({"speaker": "borrower", "text": text, **timing})

    def agent(self, r: AgentReply, **timing):
        self.turns.append({"speaker": "agent", "text": r.say, "asks": r.asks, "action": r.action,
                           "verified_at_say": r.verified_at_say, "llm_ms": r.llm_ms,
                           "llm_calls": r.llm_calls, "error": r.error, **timing})


def _tag(idx: int, r: AgentReply) -> str:
    # The mark name carries the agent's structured `asks` so the simulator can pick its scripted
    # reply without parsing speech. A real Twilio call just echoes it back.
    return f"agent:{idx}|asks:{r.asks}|end:{int(r.end_call)}"


async def _text_loop(ws: WebSocket, sid: str, session: CallSession, rec: Recorder):
    reply = session.greeting()
    rec.agent(reply)
    await ws.send_json({"event": "sim_text", "streamSid": sid, "text": reply.say})
    await ws.send_json(mulaw.mark_msg(sid, _tag(0, reply)))
    idx = 1
    while not session.ended:
        msg = json.loads(await ws.receive_text())
        ev = msg.get("event")
        if ev == "stop":
            break
        if ev != "sim_text":
            continue
        t0 = time.perf_counter()
        rec.borrower(msg["text"])
        reply = await session.handle(msg["text"])
        turn_ms = int((time.perf_counter() - t0) * 1000)
        rec.agent(reply, turn_ms=turn_ms)
        await ws.send_json({"event": "sim_text", "streamSid": sid, "text": reply.say})
        await ws.send_json(mulaw.mark_msg(sid, _tag(idx, reply)))
        idx += 1


async def _audio_loop(ws: WebSocket, sid: str, session: CallSession, rec: Recorder):
    tts = make_tts()
    finals: asyncio.Queue = asyncio.Queue()
    state = {"speaking": None, "t0_wall": None, "playing_until": 0.0}

    async def on_final(text: str, speech_end_audio_s: float, final_wall: float):
        await finals.put((text, speech_end_audio_s, final_wall))

    async def on_interim(text: str):
        task = state["speaking"]
        if task and not task.done() and len(text.split()) >= 2:   # barge-in
            task.cancel()
            await ws.send_json(mulaw.clear_msg(sid))
            log.info("barge-in: %s", text)

    stt = DeepgramStream(on_final, on_interim)
    await stt.start()

    async def speak(idx: int, reply: AgentReply, t_ref: float | None, timing: dict):
        t_text = time.perf_counter()
        first = None
        total = 0
        async for chunk in tts.stream(reply.say, reply.lang):
            if first is None:
                first = time.perf_counter()
                timing["tts_first_ms"] = int((first - t_text) * 1000)
                if t_ref is not None:
                    timing["turn_ms"] = int((time.time() - t_ref) * 1000)
            for f in mulaw.frames(chunk):
                total += len(f)
                await ws.send_json(mulaw.media_msg(sid, f))
        timing["tts_cached"] = tts.last_cached
        await ws.send_json(mulaw.mark_msg(sid, _tag(idx, reply)))
        state["playing_until"] = time.time() + total / 8000

    async def worker():
        idx = 0
        greet = session.greeting()
        timing: dict = {}
        state["speaking"] = asyncio.create_task(speak(idx, greet, None, timing))
        try:
            await state["speaking"]
        except asyncio.CancelledError:
            pass
        rec.agent(greet, **timing)
        while not session.ended:
            text, end_audio_s, final_wall = await finals.get()
            speech_end_wall = (state["t0_wall"] or final_wall) + end_audio_s
            rec.borrower(text, stt_ms=int((final_wall - speech_end_wall) * 1000))
            idx += 1
            reply = await session.handle(text)
            timing = {}
            state["speaking"] = asyncio.create_task(speak(idx, reply, speech_end_wall, timing))
            try:
                await state["speaking"]
            except asyncio.CancelledError:
                timing["barged_in"] = True
            rec.agent(reply, **{k: v for k, v in timing.items() if k != "barged_in"})
        # let the last line finish playing before hanging up
        await asyncio.sleep(max(0.0, state["playing_until"] - time.time()) + 0.3)

    work = asyncio.create_task(worker())
    try:
        while not work.done():
            recv = asyncio.create_task(ws.receive_text())
            done, _ = await asyncio.wait({recv, work}, return_when=asyncio.FIRST_COMPLETED)
            if recv not in done:
                recv.cancel()
                break
            msg = json.loads(recv.result())
            ev = msg.get("event")
            if ev == "media":
                if state["t0_wall"] is None:
                    state["t0_wall"] = time.time() - int(msg["media"].get("timestamp", 0)) / 1000
                await stt.send(mulaw.unb64(msg["media"]["payload"]))
            elif ev == "stop":
                break
        if work.done() and work.exception():
            raise work.exception()
    finally:
        work.cancel()
        await stt.close()
