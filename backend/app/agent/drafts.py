"""Code the agent is testing in one turn: what the user has allowed it, and how it went."""

import json
from dataclasses import dataclass, field
from typing import Any

from app.models import ToolSnapshot, ToolTest


@dataclass
class Drafts:
    _allowed: list[tuple[ToolSnapshot, str]] = field(default_factory=list)
    # By the fingerprint of the code that ran.
    tests: dict[str, ToolTest] = field(default_factory=dict)

    def allow(self, snapshot: ToolSnapshot, inputs: dict[str, Any]) -> None:
        # Anything but reading is approved for one run only.
        if set(snapshot.methods) <= {"GET"}:
            self._allowed.append((snapshot, json.dumps(inputs, sort_keys=True)))

    def allows(self, wanted: ToolSnapshot, inputs: dict[str, Any]) -> bool:
        """Without hosts there is nothing to allow. Otherwise one earlier approval has to
        cover all of it, with the same inputs; only the code may differ."""
        if not wanted.hosts:
            return True
        text = json.dumps(inputs, sort_keys=True)
        return any(
            text == earlier_inputs
            and wanted.connection_id == earlier.connection_id
            and wanted.allow_local <= earlier.allow_local
            and set(wanted.hosts) <= set(earlier.hosts)
            and set(wanted.methods) <= set(earlier.methods)
            and set(wanted.secrets) <= set(earlier.secrets)
            and set(wanted.secret_places) <= set(earlier.secret_places)
            for earlier, earlier_inputs in self._allowed
        )
