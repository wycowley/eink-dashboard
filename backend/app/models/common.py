from datetime import datetime

from pydantic import BaseModel, ConfigDict


class Model(BaseModel):
    """Rejects unknown fields."""

    model_config = ConfigDict(extra="forbid")


class Stored(Model):
    id: str
    created_at: datetime
    updated_at: datetime
