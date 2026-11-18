"""Maps data-layer exceptions to HTTP responses. Registered in `main.py`."""

import sqlite3
from typing import TypeVar

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.db.namespaces import NamespaceInUse
from app.db.placements import UnknownWidget
from app.db.widgets import WidgetInUse
from app.display.screenshot import BrowserUnavailable
from app.services.errors import (
    BuiltinTool,
    InvalidTool,
    NotFound,
    SecretRequestError,
    ToolInUse,
    TriggerCycle,
    UnknownTool,
)

# Starlette renamed the 422 constant across versions.
UNPROCESSABLE = 422

T = TypeVar("T")  # no PEP 695 generics on 3.11


def not_found(what: str, id_: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} {id_} not found")


def found(value: T | None, what: str, id_: str) -> T:
    """Raise 404 if `value` is None/False."""
    if value is None or value is False:
        raise not_found(what, id_)
    return value


def _error(code: int, detail) -> JSONResponse:
    return JSONResponse(status_code=code, content={"detail": detail})


def register(app: FastAPI) -> None:
    @app.exception_handler(NamespaceInUse)
    async def _namespace_in_use(_: Request, exc: NamespaceInUse) -> JSONResponse:
        return _error(
            status.HTTP_409_CONFLICT,
            {"message": "namespace still has tools", "tools": exc.tool_names},
        )

    @app.exception_handler(WidgetInUse)
    async def _widget_in_use(_: Request, exc: WidgetInUse) -> JSONResponse:
        return _error(
            status.HTTP_409_CONFLICT,
            {"message": "widget is used by screens", "screens": exc.screen_names},
        )

    @app.exception_handler(UnknownWidget)
    async def _unknown_widget(_: Request, exc: UnknownWidget) -> JSONResponse:
        return _error(UNPROCESSABLE, str(exc))

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, exc: NotFound) -> JSONResponse:
        return _error(status.HTTP_404_NOT_FOUND, str(exc))

    @app.exception_handler(BrowserUnavailable)
    async def _browser_unavailable(_: Request, exc: BrowserUnavailable) -> JSONResponse:
        return _error(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))

    @app.exception_handler(TriggerCycle)
    async def _trigger_cycle(_: Request, exc: TriggerCycle) -> JSONResponse:
        return _error(UNPROCESSABLE, str(exc))

    @app.exception_handler(UnknownTool)
    async def _unknown_tool(_: Request, exc: UnknownTool) -> JSONResponse:
        return _error(UNPROCESSABLE, str(exc))

    @app.exception_handler(InvalidTool)
    async def _invalid_tool(_: Request, exc: InvalidTool) -> JSONResponse:
        return _error(UNPROCESSABLE, str(exc))

    @app.exception_handler(BuiltinTool)
    async def _builtin_tool(_: Request, exc: BuiltinTool) -> JSONResponse:
        return _error(status.HTTP_409_CONFLICT, str(exc))

    @app.exception_handler(ToolInUse)
    async def _tool_in_use(_: Request, exc: ToolInUse) -> JSONResponse:
        return _error(
            status.HTTP_409_CONFLICT,
            {"message": "tool is used by automations", "automations": exc.automations},
        )

    @app.exception_handler(SecretRequestError)
    async def _secret_request(_: Request, exc: SecretRequestError) -> JSONResponse:
        return _error(status.HTTP_409_CONFLICT, str(exc))

    @app.exception_handler(ValidationError)
    async def _validation(_: Request, exc: ValidationError) -> JSONResponse:
        # e.g. a placement resize that pushes the box off the panel.
        return _error(
            UNPROCESSABLE,
            exc.errors(include_url=False, include_context=False),
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def _integrity(_: Request, exc: sqlite3.IntegrityError) -> JSONResponse:
        # Unique-name collisions and dangling references.
        return _error(status.HTTP_409_CONFLICT, f"conflicts with existing data: {exc}")
