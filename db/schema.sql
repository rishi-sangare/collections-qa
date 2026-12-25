-- One row per persona-suite run (or per batch of real calls).
CREATE TABLE IF NOT EXISTS runs (
    id            TEXT PRIMARY KEY,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    channel       TEXT NOT NULL,              -- text | audio | phone
    git_sha       TEXT,
    prompt_sha    TEXT,
    llm_model     TEXT,
    tts_provider  TEXT,
    stt_provider  TEXT,
    notes         TEXT
);

CREATE TABLE IF NOT EXISTS calls (
    id             TEXT PRIMARY KEY,
    run_id         TEXT REFERENCES runs(id) ON DELETE CASCADE,
    persona_id     TEXT,
    borrower_id    TEXT NOT NULL,
    call_at        TIMESTAMPTZ NOT NULL,      -- wall clock of the call (simulated in the suite)
    dial_allowed   BOOLEAN NOT NULL,
    connected      BOOLEAN NOT NULL DEFAULT false,
    identity_verified BOOLEAN NOT NULL DEFAULT false,
    disposition    TEXT,
    outcome        JSONB,
    error          TEXT,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at       TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS turns (
    call_id        TEXT REFERENCES calls(id) ON DELETE CASCADE,
    idx            INT NOT NULL,
    speaker        TEXT NOT NULL,             -- agent | borrower
    text           TEXT NOT NULL,
    asks           TEXT,
    action         TEXT,
    verified_at_say BOOLEAN,                  -- identity state when this line was spoken
    stt_ms         INT,                       -- borrower audio end -> final transcript (audio only)
    llm_ms         INT,                       -- all LLM calls in this turn
    llm_calls      INT,
    tts_first_ms   INT,                       -- text ready -> first audio byte
    turn_ms        INT,                       -- borrower done -> first agent audio (or text)
    tts_cached     BOOLEAN,
    error          TEXT,                      -- LLM failure on this turn (agent asked to repeat)
    PRIMARY KEY (call_id, idx)
);

CREATE TABLE IF NOT EXISTS rule_results (
    call_id   TEXT REFERENCES calls(id) ON DELETE CASCADE,
    rule      TEXT NOT NULL,
    kind      TEXT NOT NULL,                  -- compliance (blocks CI) | quality (reported)
    passed    BOOLEAN NOT NULL,
    evidence  TEXT,
    PRIMARY KEY (call_id, rule)
);

CREATE TABLE IF NOT EXISTS slot_results (
    call_id   TEXT REFERENCES calls(id) ON DELETE CASCADE,
    field     TEXT NOT NULL,
    expected  TEXT,
    actual    TEXT,
    correct   BOOLEAN NOT NULL,
    PRIMARY KEY (call_id, field)
);

-- What the mock CRM received. The idempotency key makes retried posts land once.
CREATE TABLE IF NOT EXISTS crm_events (
    id               BIGSERIAL PRIMARY KEY,
    idempotency_key  TEXT UNIQUE NOT NULL,
    call_id          TEXT NOT NULL,
    payload          JSONB NOT NULL,
    attempts_seen    INT NOT NULL DEFAULT 1,
    received_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
