import json

import asyncpg

from app.config import get_settings

_pool: asyncpg.Pool | None = None


async def pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(get_settings().database_url, min_size=1, max_size=10)
    return _pool


async def close():
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def ensure_run(run_id: str, channel: str, **meta):
    p = await pool()
    await p.execute(
        """INSERT INTO runs (id, channel, git_sha, prompt_sha, llm_model, tts_provider, stt_provider, notes)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (id) DO NOTHING""",
        run_id, channel, meta.get("git_sha"), meta.get("prompt_sha"), meta.get("llm_model"),
        meta.get("tts_provider"), meta.get("stt_provider"), meta.get("notes"))


async def insert_call(call_id, run_id, persona_id, borrower_id, call_at, dial_allowed, disposition=None):
    p = await pool()
    await p.execute(
        """INSERT INTO calls (id, run_id, persona_id, borrower_id, call_at, dial_allowed, disposition)
           VALUES ($1,$2,$3,$4,$5,$6,$7)""",
        call_id, run_id, persona_id, borrower_id, call_at, dial_allowed, disposition)


async def finish_call(call_id, outcome: dict | None, turns: list[dict], error: str | None = None):
    p = await pool()
    async with p.acquire() as c, c.transaction():
        await c.execute(
            """UPDATE calls SET connected=true, identity_verified=$2, disposition=$3, outcome=$4,
                      error=$5, ended_at=now() WHERE id=$1""",
            call_id, bool(outcome and outcome.get("identity_verified")),
            outcome.get("disposition") if outcome else None,
            json.dumps(outcome) if outcome else None, error)
        await c.executemany(
            """INSERT INTO turns (call_id, idx, speaker, text, asks, action, verified_at_say, stt_ms,
                                  llm_ms, llm_calls, tts_first_ms, turn_ms, tts_cached, error)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)""",
            [(call_id, i, t["speaker"], t["text"], t.get("asks"), t.get("action"), t.get("verified_at_say"),
              t.get("stt_ms"), t.get("llm_ms"), t.get("llm_calls"), t.get("tts_first_ms"), t.get("turn_ms"),
              t.get("tts_cached"), t.get("error")) for i, t in enumerate(turns)])
