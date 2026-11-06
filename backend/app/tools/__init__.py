"""Tool interface + registry, builtin tools, HTTP/MCP executors.

May import: llm.client (only), db/ (loading stored tool definitions), models/.
Tools never read the secrets table; callers pass secrets in.
"""

from . import builtin  # noqa: F401  (import registers each builtin tool)
