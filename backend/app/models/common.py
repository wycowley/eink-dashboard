from datetime import datetime

from pydantic import BaseModel, ConfigDict


class Model(BaseModel):
    """Base for all schemas. Unknown fields are rejected so bad agent output fails loudly."""

    model_config = ConfigDict(extra="forbid")


class Stored(Model):
    """Fields every persisted artifact gets from the database."""

    id: str
    created_at: datetime
    updated_at: datetime
