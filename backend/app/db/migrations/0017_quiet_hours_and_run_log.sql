-- App-wide settings the user changes in the web app, as JSON by key.
CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- One row per automation run, pruned after a week. No foreign key: runs outlive the automation.
CREATE TABLE automation_runs (
    id              TEXT PRIMARY KEY,
    automation_id   TEXT NOT NULL,
    automation_name TEXT NOT NULL,
    triggered_by    TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    duration_ms     INTEGER NOT NULL,
    status          TEXT NOT NULL,
    changed         INTEGER NOT NULL,
    error           TEXT
);

CREATE INDEX automation_runs_started ON automation_runs (started_at);

ALTER TABLE llm_calls ADD COLUMN run_id TEXT;

CREATE INDEX llm_calls_run ON llm_calls (run_id);
