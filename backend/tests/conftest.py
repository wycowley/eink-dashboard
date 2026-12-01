import httpx2
import pytest

from app.db.database import Database
from app.tools.sandbox import runner as sandbox_runner
from app.tools.sandbox.fetch import Fetcher


@pytest.fixture
async def db(tmp_path):
    # A real file: two connections can't share ":memory:".
    database = await Database.open(tmp_path / "test.db")
    yield database
    await database.close()


@pytest.fixture
def code_net(monkeypatch):
    """The network code tools see: `reply` answers every request, every name is public."""

    class Net:
        def __init__(self):
            self.requests: list[httpx2.Request] = []
            self.reply = lambda request: httpx2.Response(200, json={"ok": True})

        def handle(self, request):
            self.requests.append(request)
            return self.reply(request)

    net = Net()

    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(
        sandbox_runner,
        "Fetcher",
        lambda *args: Fetcher(*args, resolve=resolve, transport=httpx2.MockTransport(net.handle)),
    )
    return net
