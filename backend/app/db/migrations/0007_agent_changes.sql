-- The agent's change journal, for undo per turn. See docs/AGENTS.md.

-- `before` / `after` are the entity as JSON; NULL before = created, NULL after = deleted.
CREATE TABLE agent_changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id     TEXT NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL,
    entity      TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    before      TEXT,
    after       TEXT,
    undone_at   TEXT,
    UNIQUE (turn_id, seq)
);
