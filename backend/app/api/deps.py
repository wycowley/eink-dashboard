from typing import Annotated

from fastapi import Depends, Request

from app.agent.turns import TurnManager
from app.config import Settings
from app.db.database import Database
from app.display.loop import Display
from app.display.selection import Selector
from app.runtime.scheduler import Runner
from app.services.sign_in import SignIns


def get_db(request: Request) -> Database:
    return request.app.state.db


DB = Annotated[Database, Depends(get_db)]


def get_runner(request: Request) -> Runner:
    return request.app.state.runner


AutomationRunner = Annotated[Runner, Depends(get_runner)]


def get_turns(request: Request) -> TurnManager:
    return request.app.state.turns


Turns = Annotated[TurnManager, Depends(get_turns)]


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


AppSettings = Annotated[Settings, Depends(get_app_settings)]


def get_selector(request: Request) -> Selector:
    return request.app.state.selector


ScreenSelector = Annotated[Selector, Depends(get_selector)]


def get_panel(request: Request) -> Display | None:
    return request.app.state.display


Panel = Annotated[Display | None, Depends(get_panel)]


def get_sign_ins(request: Request) -> SignIns:
    return request.app.state.sign_ins


ConnectionSignIns = Annotated[SignIns, Depends(get_sign_ins)]
