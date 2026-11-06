from typing import Annotated

from fastapi import Depends, Request

from app.db.database import Database
from app.runtime.scheduler import Runner


def get_db(request: Request) -> Database:
    return request.app.state.db


DB = Annotated[Database, Depends(get_db)]


def get_runner(request: Request) -> Runner:
    return request.app.state.runner


AutomationRunner = Annotated[Runner, Depends(get_runner)]
