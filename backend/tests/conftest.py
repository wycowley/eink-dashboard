import pytest

from app.db.database import Database


@pytest.fixture
async def db(tmp_path):
    # A real file: two connections can't share ":memory:".
    database = await Database.open(tmp_path / "test.db")
    yield database
    await database.close()
