-- Initial schema. JSON columns are TEXT holding JSON validated by app/models.
-- Timestamps are ISO-8601 UTC strings.

CREATE TABLE connections (
    id            TEXT PRIMARY KEY,
    type          TEXT NOT NULL,
    provider      TEXT NOT NULL,
    display_name  TEXT NOT NULL,
    scopes        TEXT NOT NULL DEFAULT '[]',
    status        TEXT NOT NULL DEFAULT 'connected',
    last_ok_at    TEXT,
    last_error    TEXT,
    expires_at    TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- Kept apart from tool definitions; only db/secrets.py reads this table.
CREATE TABLE secrets (
    connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    value         TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (connection_id, name)
);

CREATE TABLE tools (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    description   TEXT NOT NULL,
    kind          TEXT NOT NULL,
    input_schema  TEXT NOT NULL,
    output_schema TEXT NOT NULL,
    secrets       TEXT NOT NULL DEFAULT '[]',
    connection_id TEXT REFERENCES connections(id) ON DELETE SET NULL,
    config        TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE automations (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    schedule        TEXT NOT NULL,
    steps           TEXT NOT NULL,
    enabled         INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL DEFAULT 'active',
    last_run_at     TEXT,
    last_run_status TEXT,
    last_error      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE widgets (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    template    TEXT NOT NULL,
    default_w   INTEGER NOT NULL,
    default_h   INTEGER NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE screens (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    rules       TEXT NOT NULL DEFAULT '{}',
    priority    INTEGER NOT NULL DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- A widget placed on a screen, in panel pixels. Each placement has its own id
-- so a drag or resize updates one row. RESTRICT: a widget can't be deleted
-- while any screen still uses it.
CREATE TABLE placements (
    id         TEXT PRIMARY KEY,
    screen_id  TEXT NOT NULL REFERENCES screens(id) ON DELETE CASCADE,
    widget_id  TEXT NOT NULL REFERENCES widgets(id) ON DELETE RESTRICT,
    x          INTEGER NOT NULL,
    y          INTEGER NOT NULL,
    w          INTEGER NOT NULL,
    h          INTEGER NOT NULL,
    z          INTEGER NOT NULL DEFAULT 0,
    condition  TEXT
);

CREATE INDEX placements_screen ON placements(screen_id);
CREATE INDEX placements_widget ON placements(widget_id);

CREATE TABLE state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    source     TEXT,
    stale      INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
