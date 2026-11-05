-- Tool namespaces: groups of tools for discovery via the Responses API's
-- tool_search. Independent of connections (keyless APIs need one too).

CREATE TABLE namespaces (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- Existing tools have no namespace. Park them in one so the NOT NULL column
-- can be added; only created if there is something to park.
INSERT INTO namespaces (id, name, description, created_at, updated_at)
SELECT 'uncategorized', 'uncategorized',
       'Tools created before namespaces existed. Move them into a real namespace.',
       strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
WHERE EXISTS (SELECT 1 FROM tools);

-- SQLite can't add a NOT NULL foreign key column, so rebuild the table.
-- RESTRICT: a namespace can't be deleted while it still has tools.
CREATE TABLE tools_new (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    description   TEXT NOT NULL,
    kind          TEXT NOT NULL,
    namespace_id  TEXT NOT NULL REFERENCES namespaces(id) ON DELETE RESTRICT,
    input_schema  TEXT NOT NULL,
    output_schema TEXT NOT NULL,
    secrets       TEXT NOT NULL DEFAULT '[]',
    connection_id TEXT REFERENCES connections(id) ON DELETE SET NULL,
    config        TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

INSERT INTO tools_new (id, name, description, kind, namespace_id, input_schema,
                       output_schema, secrets, connection_id, config, created_at, updated_at)
SELECT id, name, description, kind, 'uncategorized', input_schema,
       output_schema, secrets, connection_id, config, created_at, updated_at
FROM tools;

DROP TABLE tools;
ALTER TABLE tools_new RENAME TO tools;

CREATE INDEX tools_namespace ON tools(namespace_id);
