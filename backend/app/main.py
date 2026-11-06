"""FastAPI app. The lifespan opens the database and (later) starts the scheduler
and the Playwright browser.

Route order matters: register `/api/...` and `/render/...` routers before the
SPA's catch-all static route so the React app doesn't swallow them.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import (
    automations,
    connections,
    errors,
    health,
    namespaces,
    screens,
    state,
    tools,
    widgets,
)
from app.config import Settings, get_settings
from app.db.database import Database


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        app.state.settings = settings
        app.state.db = await Database.open(settings.db_path)
        # TODO: start runtime scheduler task and the Playwright browser here.
        try:
            yield
        finally:
            await app.state.db.close()

    app = FastAPI(title="E-ink Dashboard", lifespan=lifespan)
    errors.register(app)
    for module in (
        health,
        namespaces,
        tools,
        automations,
        widgets,
        screens,
        state,
        connections,
    ):
        app.include_router(module.router, prefix="/api")
    # TODO: agents and display routers under /api, then /render, then mount the
    # built React app last.
    return app


app = create_app()
