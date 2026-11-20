"""Errors raised by services. The API maps them to status codes in `api/errors.py`;
agent tools return them to the model as text."""


class NotFound(LookupError):
    def __init__(self, what: str, id_: str):
        super().__init__(f"{what} {id_} not found")
        self.what = what
        self.id = id_


class TriggerCycle(ValueError):
    """The change would make automations trigger each other forever."""

    def __init__(self, cycle: list[str]):
        super().__init__(
            "these automations would trigger each other forever: " + " → ".join(cycle)
        )
        self.cycle = cycle


class UnknownTool(ValueError):
    def __init__(self, name: str):
        super().__init__(f"no tool named {name!r}")
        self.name = name


class InvalidTool(ValueError):
    """A tool definition that can't work as written."""


class BuiltinTool(PermissionError):
    def __init__(self, action: str):
        super().__init__(f"builtin tools are defined in code and can't be {action}")


class ToolInUse(ValueError):
    def __init__(self, name: str, automations: list[str]):
        super().__init__(f"tool {name!r} is used by automations: {', '.join(automations)}")
        self.automations = automations


class UserRequestError(ValueError):
    """A request to the user that is gone, or an answer it can't take."""
