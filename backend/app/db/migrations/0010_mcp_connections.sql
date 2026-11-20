-- A remote MCP server's URL, on its `mcp` connection. See docs/AUTHENTICATION.md.
ALTER TABLE connections ADD COLUMN url TEXT;
