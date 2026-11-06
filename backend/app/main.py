"""FastAPI app. The lifespan opens the database, starts the automation scheduler
and (later) the Playwright browser.

Route order matters: register `/api/...` and `/render/...` routers before the
SPA's catch-all static route so the web app doesn't swallow them.
"""

import asyncio
import contextlib
import logging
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
from app.runtime.scheduler import Runner, scheduler_loop


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    # Uvicorn only configures its own loggers; this makes app.* INFO logs
    # (e.g. each automation run) show up in the server output.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s - %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        app.state.settings = settings
        app.state.db = await Database.open(settings.db_path)
        app.state.runner = Runner(app.state.db, timeout=settings.automation_timeout_seconds)
        scheduler = None
        if settings.scheduler_enabled:
            scheduler = asyncio.create_task(
                scheduler_loop(app.state.runner, settings.scheduler_tick_seconds)
            )
        # TODO: start the Playwright browser here.
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await scheduler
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
    # built Angular app (frontend/dist) last.
    return app


app = create_app()
