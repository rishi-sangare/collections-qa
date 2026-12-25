"""Mock CRM. Verifies the signature, stores each outcome once per Idempotency-Key, and can be told
to fail a share of first attempts (CRM_FAIL_RATE) so the client's retries get exercised."""
import hashlib
import hmac
import json
import os
import random

import asyncpg
from fastapi import FastAPI, Header, HTTPException, Request

DB = os.getenv("DATABASE_URL", "postgresql://cqa:cqa@127.0.0.1:55450/cqa")
SECRET = os.getenv("CRM_SECRET", "local-dev-secret")
FAIL_RATE = float(os.getenv("CRM_FAIL_RATE", "0"))
_rng = random.Random(42)
app = FastAPI(title="mock-crm")
_seen_once: set[str] = set()


@app.on_event("startup")
async def _start():
    app.state.pool = await asyncpg.create_pool(DB, min_size=1, max_size=4)


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/webhook/call-outcome")
async def call_outcome(request: Request, idempotency_key: str = Header(...), x_signature: str = Header(...)):
    body = await request.body()
    want = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, x_signature):
        raise HTTPException(401, "bad signature")
    if FAIL_RATE and idempotency_key not in _seen_once and _rng.random() < FAIL_RATE:
        _seen_once.add(idempotency_key)
        raise HTTPException(503, "simulated outage")
    payload = json.loads(body)
    row = await app.state.pool.fetchrow(
        """INSERT INTO crm_events (idempotency_key, call_id, payload) VALUES ($1,$2,$3)
           ON CONFLICT (idempotency_key) DO UPDATE SET attempts_seen = crm_events.attempts_seen + 1
           RETURNING id, attempts_seen""",
        idempotency_key, payload["call_id"], json.dumps(payload))
    return {"id": row["id"], "duplicate": row["attempts_seen"] > 1}
