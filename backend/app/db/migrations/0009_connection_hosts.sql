-- Hosts a connection's secrets may be sent to by http tools. See docs/AUTHENTICATION.md.
ALTER TABLE connections ADD COLUMN allowed_hosts TEXT NOT NULL DEFAULT '[]';
