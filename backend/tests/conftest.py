import pytest

from app.db.database import Database


@pytest.fixture
async def db():
    database = await Database.open(":memory:")
    yield database
    await database.close()
