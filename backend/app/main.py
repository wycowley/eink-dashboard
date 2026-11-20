"""FastAPI app. Register `/api`, `/render` and `/oauth` routers before the SPA catch-all."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import (
    automations,
    connections,
    display,
    errors,
    health,
    namespaces,
    oauth,
    render,
    screens,
    state,
    threads,
    tools,
    usage,
    widgets,
)
from app.agent.turns import TurnManager
from app.auth.callbacks import OAuthCallbacks
from app.config import Settings, get_settings
from app.db import threads as thread_repo
from app.db.database import Database
from app.display.selection import Selector
from app.llm import usage as llm_usage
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
        app.state.selector = Selector(app.state.db)
        app.state.runner = Runner(app.state.db, timeout=settings.automation_timeout_seconds)
        await thread_repo.fail_running_turns(app.state.db, "interrupted by a restart")
        app.state.oauth_callbacks = OAuthCallbacks()
        app.state.turns = TurnManager(
            app.state.db, settings, app.state.runner, app.state.oauth_callbacks
        )
        llm_usage.configure(app.state.db, settings.llm_prices)
        scheduler = None
        if settings.scheduler_enabled:
            scheduler = asyncio.create_task(
                scheduler_loop(app.state.runner, settings.scheduler_tick_seconds)
            )
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await scheduler
            await app.state.turns.shutdown()
            await app.state.runner.shutdown()
            llm_usage.configure(None, {})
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
        display,
        state,
        connections,
        threads,
        usage,
    ):
        app.include_router(module.router, prefix="/api")
    app.include_router(render.router)
    app.include_router(oauth.router)
    # TODO: mount the built Angular app
    # (frontend/dist) last.
    return app


app = create_app()
