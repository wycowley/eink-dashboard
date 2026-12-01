-- What the user has approved, by the fingerprint of its exact content (models/approval.py).

-- No foreign keys, so undoing a delete finds its approval again.
CREATE TABLE approvals (
    subject_id  TEXT NOT NULL,
    hash        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    snapshot    TEXT NOT NULL,
    turn_id     TEXT,
    approved_at TEXT NOT NULL,
    PRIMARY KEY (subject_id, hash)
);
