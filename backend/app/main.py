"""FastAPI app. Register `/api` and `/render` routers before the SPA catch-all."""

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
    # Show app.* INFO logs (uvicorn only configures its own).
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s - %(message)s")
    # Request URLs can contain API keys (e.g. OpenWeather's appid).
    for name in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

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
            await app.state.runner.shutdown()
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
