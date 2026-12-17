"""FastAPI app. Register `/api`, `/render` and `/oauth` routers before the SPA catch-all."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta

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
    runs,
    screens,
    settings as app_settings,
    spa,
    state,
    threads,
    tools,
    usage,
    widgets,
)
from app.agent.turns import TurnManager
from app.auth.callbacks import OAuthCallbacks
from app.config import Settings, get_settings
from app.db import settings as settings_repo
from app.db import threads as thread_repo
from app.db.database import Database
from app.display.driver import open_driver
from app.display.loop import Display
from app.display.selection import Selector
from app.inputs.knob import open_knob
from app.llm import usage as llm_usage
from app.runtime import clock
from app.runtime.scheduler import Runner, scheduler_loop
from app.services.sign_in import SignIns

log = logging.getLogger(__name__)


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
        clock.apply_timezone(await settings_repo.timezone(app.state.db))
        app.state.selector = Selector(app.state.db)
        app.state.runner = Runner(
            app.state.db,
            timeout=settings.automation_timeout_seconds,
            keep_runs_days=settings.run_log_days,
        )
        await thread_repo.fail_running_turns(app.state.db, "interrupted by a restart")
        app.state.oauth_callbacks = OAuthCallbacks()
        app.state.turns = TurnManager(
            app.state.db, settings, app.state.runner, app.state.oauth_callbacks
        )
        app.state.sign_ins = SignIns(app.state.db, app.state.oauth_callbacks)
        llm_usage.configure(app.state.db, settings.llm_prices)
        app.state.display = None
        display_task = None
        try:
            driver = open_driver(settings)
        except Exception:
            log.exception("e-ink panel unavailable (run deploy/setup-pi.sh); running without it")
            driver = None
        if driver:
            app.state.display = Display(
                app.state.db,
                app.state.selector,
                driver,
                full_refresh_every=timedelta(hours=settings.display_full_refresh_hours),
            )
            display_task = asyncio.create_task(app.state.display.run())
        knob = None
        if app.state.display is not None:

            async def switch_screen(clicks: int) -> None:
                await app.state.selector.step(clicks)
                app.state.display.poke()

            try:
                knob = open_knob(settings, switch_screen)
            except Exception:
                log.exception("knob unavailable; running without it")
        scheduler = None
        if settings.scheduler_enabled:
            scheduler = asyncio.create_task(
                scheduler_loop(
                    app.state.runner,
                    settings.scheduler_tick_seconds,
                    on_minute=app.state.display.poke if app.state.display else None,
                )
            )
        try:
            yield
        finally:
            if knob is not None:
                await knob.close()
            for task in (scheduler, display_task):
                if task is not None:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            if app.state.display is not None:
                await app.state.display.close()
            await app.state.turns.shutdown()
            await app.state.sign_ins.shutdown()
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
        runs,
        app_settings,
    ):
        app.include_router(module.router, prefix="/api")
    app.include_router(render.router)
    app.include_router(oauth.router)
    spa.mount(app, settings.frontend_dist)
    return app


app = create_app()
