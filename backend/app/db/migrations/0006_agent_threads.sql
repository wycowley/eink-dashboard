-- Agent threads and LLM usage. See docs/AGENTS.md.

CREATE TABLE threads (
    id          TEXT PRIMARY KEY,
    -- Empty until the first message names it.
    title       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE turns (
    id          TEXT PRIMARY KEY,
    thread_id   TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    status      TEXT NOT NULL,
    error       TEXT,
    started_at  TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX turns_thread ON turns (thread_id, started_at);

-- `item` is a Responses API item exactly as sent to or received from the model.
CREATE TABLE thread_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    turn_id     TEXT NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
    item        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE INDEX thread_items_thread ON thread_items (thread_id, id);

-- No foreign keys: usage history outlives the thread or automation it came from.
CREATE TABLE llm_calls (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    at                  TEXT NOT NULL,
    source              TEXT NOT NULL,
    thread_id           TEXT,
    turn_id             TEXT,
    automation_id       TEXT,
    model               TEXT NOT NULL,
    input_tokens        INTEGER NOT NULL,
    cached_input_tokens INTEGER NOT NULL,
    output_tokens       INTEGER NOT NULL,
    reasoning_tokens    INTEGER NOT NULL,
    duration_ms         INTEGER NOT NULL,
    cost_usd            REAL,
    error               TEXT
);

CREATE INDEX llm_calls_at ON llm_calls (at);
CREATE INDEX llm_calls_thread ON llm_calls (thread_id, id);
