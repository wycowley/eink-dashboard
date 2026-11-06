"""Maps data-layer exceptions to HTTP responses, so routers stay thin.

Registered once in `main.py`. Routers raise or let these propagate instead of
wrapping every call in try/except.
"""

import sqlite3
from typing import TypeVar

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.db.namespaces import NamespaceInUse
from app.db.placements import UnknownWidget
from app.db.widgets import WidgetInUse

# Literal: Starlette renamed the 422 constant across versions.
UNPROCESSABLE = 422

T = TypeVar("T")  # requires-python is 3.11, so no PEP 695 generics


def not_found(what: str, id_: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} {id_} not found")


def found(value: T | None, what: str, id_: str) -> T:
    """Return `value`, or raise 404 if the data layer returned None/False."""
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

    @app.exception_handler(ValidationError)
    async def _validation(_: Request, exc: ValidationError) -> JSONResponse:
        # Raised by the data layer when it re-validates a merged partial update
        # (e.g. a placement resize that pushes the box off the panel).
        return _error(
            UNPROCESSABLE,
            exc.errors(include_url=False, include_context=False),
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def _integrity(_: Request, exc: sqlite3.IntegrityError) -> JSONResponse:
        # Fallback for unique-name collisions and dangling references that the
        # routers don't pre-check.
        return _error(status.HTTP_409_CONFLICT, f"conflicts with existing data: {exc}")
