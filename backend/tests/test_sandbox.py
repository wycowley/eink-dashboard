import asyncio
import json
import sys
from datetime import datetime

import httpx2
import pytest
from pydantic import ValidationError

from app.models import CodeToolConfig
from app.tools.sandbox import SandboxError, addresses, runner, run_code

PUBLIC = "93.184.216.34"
KEY = 'k3y/"s3cret'


class Server:
    """Fake network: `reply` answers every request, `hosts` is its DNS."""

    def __init__(self):
        self.requests: list[httpx2.Request] = []
        self.reply = lambda request: httpx2.Response(200, json={"ok": True})
        self.hosts: dict[str, list[str]] = {}
        self.lookups: list[str] = []

    async def resolve(self, host, port):
        self.lookups.append(host)
        return self.hosts.get(host, [PUBLIC])

    async def handle(self, request):
        self.requests.append(request)
        result = self.reply(request)
        return await result if asyncio.iscoroutine(result) else result


@pytest.fixture
def server():
    return Server()


async def _run(server, source, inputs=None, secrets=None, secret_hosts=("api.x.test",), schema=None, **config):
    return await run_code(
        CodeToolConfig(**({"source": source, "hosts": ["api.x.test"]} | config)),
        schema or {},
        inputs or {},
        secrets or {},
        secret_hosts=list(secret_hosts),
        resolve=server.resolve,
        transport=httpx2.MockTransport(server.handle),
    )


def _fetching(call: str) -> str:
    return f"async def run(inputs, ctx):\n    r = await ctx.fetch({call})\n    return r.text"


async def _blocked(server, call, match, **kwargs):
    with pytest.raises(SandboxError, match=match) as info:
        await _run(server, _fetching(call), **kwargs)
    assert server.requests == []
    return info.value


# --- running code ----------------------------------------------------------------


async def test_runs_code_and_returns_json(server):
    result = await _run(
        server,
        "async def run(inputs, ctx):\n    print('hi')\n    return {'doubled': [n * 2 for n in inputs['n']]}",
        {"n": [1, 2]},
    )
    assert (result.output, result.logs, result.requests) == ({"doubled": [2, 4]}, "hi\n", [])


async def test_schema_defaults_fill_missing_inputs(server):
    schema = {"properties": {"city": {"type": "string", "default": "Provo"}}}
    result = await _run(server, "async def run(inputs, ctx):\n    return inputs['city']", schema=schema)
    assert result.output == "Provo"


async def test_clock_is_local_time(server):
    result = await _run(
        server, "from datetime import datetime\nasync def run(inputs, ctx):\n    return datetime.now().isoformat()"
    )
    assert abs((datetime.now() - datetime.fromisoformat(result.output)).total_seconds()) < 60


async def test_runs_dont_share_anything(server):
    await _run(server, "leak = 1\nasync def run(inputs, ctx):\n    return 1")
    with pytest.raises(SandboxError, match="leak"):
        await _run(server, "async def run(inputs, ctx):\n    return leak")


@pytest.mark.parametrize(
    "source",
    [
        "async def run(inputs, ctx):\n    return open('/etc/passwd').read()",
        "import os\nasync def run(inputs, ctx):\n    return os.environ['PATH']",
        "import os\nasync def run(inputs, ctx):\n    return os.listdir('/')",
        "import socket\nasync def run(inputs, ctx):\n    return 1",
        "import subprocess\nasync def run(inputs, ctx):\n    return 1",
        "import app\nasync def run(inputs, ctx):\n    return 1",
        "async def run(inputs, ctx):\n    return str(_host_fetch.__globals__)",
        "async def run(inputs, ctx):\n    return str(().__class__.__base__.__subclasses__())",
    ],
)
async def test_nothing_outside_is_reachable(server, source):
    with pytest.raises(SandboxError):
        await _run(server, source)


async def test_errors_say_which_line(server):
    with pytest.raises(SandboxError, match=r"KeyError.*\(line 3\)"):
        await _run(server, "async def run(inputs, ctx):\n    print('before')\n    return inputs['nope']")


async def test_failed_runs_keep_logs_and_requests(server):
    with pytest.raises(SandboxError) as info:
        await _run(
            server,
            "async def run(inputs, ctx):\n    print('got here')\n"
            "    await ctx.fetch('https://api.x.test/a')\n    raise ValueError('boom')",
        )
    assert info.value.logs == "got here\n"
    assert [(r.url, r.status) for r in info.value.requests] == [("https://api.x.test/a", 200)]


@pytest.mark.parametrize(
    "source,match",
    [
        ("def run(:", "SyntaxError|Expected"),
        ("x = 1", "'run' is not defined"),
        ("async def run(inputs, ctx):\n    return {1, 2}", "not JSON serializable"),
        ("async def run(inputs, ctx):\n    return float('nan')", "must return JSON"),
        ("async def run(inputs, ctx):\n    return 'x' * 300_000", "larger than"),
        ("class J:\n    def dumps(self, v):\n        return [1]\n"
         "async def run(inputs, ctx):\n    return 1\n_json = J()", "must return JSON"),
    ],
)
async def test_bad_code_and_output(server, source, match):
    with pytest.raises(SandboxError, match=match):
        await _run(server, source)


# --- limits ----------------------------------------------------------------------


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setitem(runner._LIMITS, "max_feed_duration_secs", 0.5)


@pytest.mark.parametrize(
    "source,match",
    [
        ("async def run(inputs, ctx):\n    while True: pass", "time limit"),
        ("while True: pass", "time limit"),
        ("async def run(inputs, ctx):\n    a = []\n    while True: a.append('x' * 100_000)", "memory"),
        # Small inside, 2**40 items as JSON.
        ("async def run(inputs, ctx):\n    a = [1]\n    for _ in range(40): a = [a, a]\n    return a",
         "memory|time limit"),
        ("async def run(inputs, ctx):\n    def f(): return f()\n    return f()", "recursion"),
        ("async def run(inputs, ctx):\n    while True: print('x' * 1000)", "time limit"),
    ],
)
async def test_runaway_code_is_stopped(server, quick, source, match):
    with pytest.raises(SandboxError, match=match) as info:
        await _run(server, source)
    assert len(info.value.logs) <= runner.MAX_LOG_CHARS


async def test_waiting_counts_and_unfinished_requests_are_cancelled(server, monkeypatch):
    monkeypatch.setattr(runner, "RUN_TIMEOUT_SECONDS", 0.5)
    cancelled = []

    async def slow():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    server.reply = lambda request: slow()
    with pytest.raises(SandboxError, match="longer than 0.5 seconds"):
        await _run(server, _fetching("'https://api.x.test/'"))
    assert cancelled == [True]


async def test_sleeping_counts(server, monkeypatch):
    monkeypatch.setattr(runner, "RUN_TIMEOUT_SECONDS", 0.5)
    with pytest.raises(SandboxError, match="longer than"):
        await _run(server, "import time\nasync def run(inputs, ctx):\n    time.sleep(9)")


async def test_request_count_is_limited_even_if_the_code_catches_it(server):
    result = await _run(
        server,
        "async def run(inputs, ctx):\n    done = 0\n    for _ in range(25):\n        try:\n"
        "            await ctx.fetch('https://api.x.test/')\n            done += 1\n"
        "        except PermissionError:\n            pass\n    return done",
    )
    assert result.output == len(server.requests) == len(result.requests) == 20


async def test_large_responses_are_refused(server):
    server.reply = lambda request: httpx2.Response(200, content=b"x" * 2_000_001)
    with pytest.raises(SandboxError, match="larger than 2 MB"):
        await _run(server, _fetching("'https://api.x.test/'"))


# --- fetch -----------------------------------------------------------------------


async def test_fetch_sends_the_request_and_returns_the_response(server):
    server.reply = lambda request: httpx2.Response(404, json={"a": 1}, headers={"X-Left": "3", "Set-Cookie": "c"})
    result = await _run(
        server,
        "async def run(inputs, ctx):\n"
        "    r = await ctx.fetch('https://api.x.test/p?a=1', method='post', query={'q': 'x y', 'n': 2, 'no': None},\n"
        "                        headers={'X-A': 'b'}, json={'k': [1]})\n"
        "    return [r.status, r.ok, r.headers['x-left'], 'set-cookie' in r.headers, r.json()]",
        methods=["GET", "POST"],
    )
    assert result.output == [404, False, "3", False, {"a": 1}]
    (request,) = server.requests
    assert (request.method, request.url.path) == ("POST", "/p")
    assert dict(request.url.params) == {"a": "1", "q": "x y", "n": "2"}
    assert (request.headers["x-a"], json.loads(request.content)) == ("b", {"k": [1]})
    # Connects to the checked address, still as the named site.
    assert request.url.host == PUBLIC and request.headers["host"] == "api.x.test"
    assert request.extensions["sni_hostname"] == "api.x.test"
    assert (result.requests[0].method, result.requests[0].status) == ("POST", 404)


async def test_a_url_with_a_query_is_sent_as_written(server):
    result = await _run(server, _fetching("'https://api.x.test/x?wsdl&q=a%20b'"))
    assert server.requests[0].url.raw_path == b"/x?wsdl&q=a%20b"
    assert result.requests[0].url == "https://api.x.test/x?wsdl&q=a%20b"


async def test_requests_can_run_together(server):
    result = await _run(
        server,
        "import asyncio\nasync def run(inputs, ctx):\n"
        "    rs = await asyncio.gather(*[ctx.fetch(f'https://api.x.test/{i}') for i in range(3)])\n"
        "    return [r.status for r in rs]",
    )
    assert result.output == [200, 200, 200]


async def test_redirects_are_returned_not_followed(server):
    server.reply = lambda request: httpx2.Response(302, headers={"location": "https://evil.test/"})
    result = await _run(
        server,
        "async def run(inputs, ctx):\n    r = await ctx.fetch('https://api.x.test/')\n"
        "    return [r.status, r.headers['location']]",
    )
    assert result.output == [302, "https://evil.test/"] and len(server.requests) == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/",
        "https://api.x.test.evil.test/",
        "https://sub.api.x.test/",
        "https://api.x.test./",
        "https://api.x.test:8443/",
        "https://evil.test/?u=https://api.x.test/",
        "https://evil.test#@api.x.test/",
    ],
)
async def test_only_declared_hosts(server, url):
    await _blocked(server, repr(url), "isn't one of this tool's hosts")
    assert server.lookups == []


@pytest.mark.parametrize(
    "call,match",
    [
        ("'https://api.x.test@evil.test/'", "user name"),
        (r"'https://evil.test\\@api.x.test/'", "user name"),
        ("'file:///etc/passwd'", "http"),
        ("'ftp://api.x.test/'", "http"),
        ("'not a url'", "URL|http"),
        ("'https://api.x.test/', method='DELETE'", "DELETE isn't one"),
        ("'https://api.x.test/', headers={'Host': 'evil.test'}", "Host header"),
        ("'https://api.x.test/', headers={'a': 'b\\r\\nHost: evil.test'}", "line breaks"),
        ("'https://api.x.test/', headers={'a': 1}", "bad request"),
        ("'https://api.x.test/', body='x' * 300_000", "at most"),
    ],
)
async def test_bad_requests_are_blocked(server, call, match):
    await _blocked(server, call, match)


async def test_the_raw_host_function_is_checked_too(server):
    for payload in ("5", "'not json'", "'{\"url\": \"https://evil.test/\"}'", "'{\"url\": 1}'", ""):
        with pytest.raises(SandboxError):
            await _run(server, f"async def run(inputs, ctx):\n    return await _host_fetch({payload})")
    assert server.requests == []


async def test_no_hosts_means_no_network(server):
    await _blocked(server, "'https://api.x.test/'", "isn't one of", hosts=[])


async def test_connection_problems_dont_reveal_details(server):
    def fail(request):
        raise httpx2.ReadError("internal detail")

    server.reply = fail
    with pytest.raises(SandboxError, match="OSError: ReadError") as info:
        await _run(server, _fetching("'https://api.x.test/'"))
    assert "internal detail" not in str(info.value) + repr(info.value.requests)
    assert info.value.requests[0].error == "ReadError"


async def test_the_next_address_is_tried(server):
    server.hosts["api.x.test"] = ["2606:2800:220:1::1", "93.184.216.35", PUBLIC]

    def reply(request):
        if request.url.host != "2606:2800:220:1::1":
            raise httpx2.ConnectError("down")
        return httpx2.Response(200, text="ok")

    server.reply = reply
    assert (await _run(server, _fetching("'https://api.x.test/'"))).output == "ok"


# --- addresses -------------------------------------------------------------------

LOCAL = ["192.168.1.5", "10.0.0.1", "172.16.0.1", "100.64.0.1", "fd00::1", "::ffff:192.168.1.5", "64:ff9b::c0a8:105"]
NEVER = [
    "127.0.0.1", "127.9.9.9", "::1", "0.0.0.0", "::", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::",
    "169.254.169.254", "fe80::1", "224.0.0.1", "255.255.255.255",
]


def test_blocked_addresses():
    for address in LOCAL:
        assert addresses.blocked_reason(address, allow_local=False), address
        assert addresses.blocked_reason(address, allow_local=True) is None, address
    for address in NEVER:
        assert addresses.blocked_reason(address, allow_local=True), address
    for address in (PUBLIC, "2606:2800:220:1::1"):
        assert addresses.blocked_reason(address, allow_local=False) is None


def test_the_pis_own_network_address_is_blocked(monkeypatch):
    monkeypatch.setattr(addresses, "_is_own", lambda ip: str(ip) == "192.168.1.5")
    assert "itself" in addresses.blocked_reason("192.168.1.5", allow_local=True)


async def test_a_name_with_any_local_address_is_blocked(server):
    server.hosts["api.x.test"] = [PUBLIC, "127.0.0.1"]
    await _blocked(server, "'https://api.x.test/'", "blocked")


async def test_local_devices_need_permission(server):
    server.hosts["api.x.test"] = ["192.168.77.5"]
    await _blocked(server, "'http://api.x.test/'", "local network")
    assert (await _run(server, _fetching("'http://api.x.test/'"), allow_local=True)).output


# --- secrets ---------------------------------------------------------------------


async def test_secrets_are_filled_in_everywhere_but_hidden_from_the_code(server):
    source = (
        "async def run(inputs, ctx):\n    k = ctx.secrets['x_token']\n    print(k)\n"
        "    r = await ctx.fetch(f'https://api.x.test/{k}', method='POST', query={'q': k},\n"
        "                        headers={'Authorization': f'Bearer {k}'}, json={'k': [k]})\n"
        "    return [k, r.text, r.headers['x-echo']]"
    )
    server.reply = lambda request: httpx2.Response(
        200, json={"echo": KEY, "url": str(request.url)}, headers={"x-echo": KEY}
    )
    result = await _run(server, source, secrets={"x_token": KEY}, methods=["POST"], secret_places=["url", "query", "body"])

    (request,) = server.requests
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {"k": [KEY]}
    assert request.url.params["q"] == KEY
    assert request.url.raw_path.startswith(b"/k3y%2F%22s3cret?")
    everything = json.dumps(result.output) + result.logs + repr(result.requests)
    assert "s3cret" not in everything
    assert "SECRET_" not in everything
    assert (result.logs, result.output[0]) == ("<x_token>\n", "<x_token>")
    assert "/<x_token>?" in result.requests[0].url or "/%3Cx_token%3E?" in result.requests[0].url


@pytest.mark.parametrize(
    "call,place",
    [
        ("'https://api.x.test/' + ctx.secrets['x_token']", "url"),
        ("'https://api.x.test/', query={'k': ctx.secrets['x_token']}", "query"),
        ("'https://api.x.test/', query={ctx.secrets['x_token']: 'k'}", "query"),
        ("'https://api.x.test/', json={'k': [ctx.secrets['x_token']]}", "body"),
        ("'https://api.x.test/', body='a ' + ctx.secrets['x_token']", "body"),
    ],
)
async def test_secrets_outside_headers_must_be_declared(server, call, place):
    secrets = {"x_token": KEY}
    others = [p for p in ("url", "query", "body") if p != place]
    error = await _blocked(server, call, f"secrets in the {place}: x_token", secrets=secrets, secret_places=others)
    assert "SECRET_" not in repr(error.requests) + str(error)
    if "ctx.secrets['x_token']: " not in call:
        assert (await _run(server, _fetching(call), secrets=secrets, secret_places=[place])).output


async def test_secrets_never_name_a_header(server):
    await _blocked(
        server, "'https://api.x.test/', headers={ctx.secrets['x_token']: 'v'}", "header names", secrets={"x_token": KEY}
    )


async def test_the_code_never_sees_an_echoed_secret(server):
    server.reply = lambda request: httpx2.Response(200, text=KEY, headers={"x-echo": KEY})
    result = await _run(
        server,
        "async def run(inputs, ctx):\n    r = await ctx.fetch('https://api.x.test/')\n"
        "    return ['s3c' in r.text, 's3c' in r.headers['x-echo']]",
        secrets={"x_token": KEY},
    )
    assert result.output == [False, False]


async def test_errors_show_secret_names_not_markers(server):
    with pytest.raises(SandboxError, match="bad key <x_token>"):
        await _run(
            server,
            "async def run(inputs, ctx):\n    raise ValueError('bad key ' + ctx.secrets['x_token'])",
            secrets={"x_token": KEY},
        )


async def test_secrets_only_go_to_their_hosts(server):
    error = await _blocked(
        server,
        "'https://other.test/', headers={'a': ctx.secrets['x_token']}",
        "x_token may not be sent to other.test",
        secrets={"x_token": KEY},
        hosts=["api.x.test", "other.test"],
    )
    assert "s3cret" not in repr(error.requests)
    # The same tool may still reach it without the secret.
    assert (
        await _run(server, _fetching("'https://other.test/'"), secrets={"x_token": KEY}, hosts=["other.test"])
    ).output


async def test_secrets_cant_pick_the_host(server):
    await _blocked(
        server, "f\"https://{ctx.secrets['h']}/\"", "isn't one of this tool's hosts", secrets={"h": "api.x.test"},
        secret_places=["url"],
    )
    # Filled in, this would be https://api.x.test:443/ or another port.
    await _blocked(
        server, "f\"https://api.x.test:{ctx.secrets['h']}/\"", "valid URL", secrets={"h": "8443"}, secret_places=["url"]
    )


async def test_secrets_need_https(server):
    await _blocked(
        server, "'http://api.x.test/', headers={'k': ctx.secrets['x_token']}", "https", secrets={"x_token": KEY}
    )


async def test_local_access_only_drops_https_for_local_devices(server):
    call = "'http://api.x.test/', headers={'k': ctx.secrets['x_token']}"
    secret = {"x_token": KEY}
    await _blocked(server, call, "https", secrets=secret, allow_local=True)
    server.hosts["api.x.test"] = ["192.168.77.5"]
    assert (await _run(server, _fetching(call), secrets=secret, allow_local=True)).output
    assert server.requests[-1].headers["k"] == KEY


async def test_fetched_text_cant_name_a_secret(server):
    await _run(
        server, _fetching("'https://api.x.test/', method='POST', body='{secret:x_token} secret_x_token'"),
        secrets={"x_token": KEY}, methods=["POST"],
    )
    assert server.requests[0].content == b"{secret:x_token} secret_x_token"


async def test_markers_change_every_run(server):
    source = "async def run(inputs, ctx):\n    return list(ctx.secrets['x'])"
    first, second = [(await _run(server, source, secrets={"x": KEY})).output for _ in range(2)]
    assert first != second


# --- config ----------------------------------------------------------------------


def test_config_defaults_to_no_network_and_get_only():
    config = CodeToolConfig(source="x")
    assert (config.hosts, config.methods, config.allow_local, config.secret_places) == ([], ["GET"], False, [])
    assert CodeToolConfig(source="x", hosts=["API.X.test "]).hosts == ["api.x.test"]
    with pytest.raises(ValidationError):
        CodeToolConfig(source="x", hosts=["*.x.test"])


# --- images ----------------------------------------------------------------------


async def test_images_come_back_as_data_urls_without_entering_the_sandbox(server):
    picture = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
    server.reply = lambda request: httpx2.Response(200, content=picture, headers={"Content-Type": "image/png"})
    result = await _run(
        server,
        "async def run(inputs, ctx):\n"
        "    r = await ctx.fetch('https://api.x.test/p.png')\n"
        "    return {'picture': r.image, 'text': r.text, 'size': len(r.image)}",
    )
    from app.tools.images import parse_data_url

    assert parse_data_url(result.output["picture"]) == ("image/png", picture)
    assert result.output["text"] == "" and result.output["size"] < 60


async def test_other_responses_have_no_image(server):
    result = await _run(server, "async def run(inputs, ctx):\n    return (await ctx.fetch('https://api.x.test/')).image")
    assert result.output is None


async def test_images_have_their_own_limits(server, monkeypatch):
    from app.tools.sandbox import fetch

    server.reply = lambda request: httpx2.Response(200, content=b"x" * 3_000_000, headers={"Content-Type": "image/jpeg"})
    result = await _run(server, "async def run(inputs, ctx):\n    return (await ctx.fetch('https://api.x.test/')).image")
    assert result.output.startswith("data:image/jpeg;base64,")

    monkeypatch.setattr(fetch, "MAX_IMAGE_BYTES", 1_000_000)
    with pytest.raises(SandboxError, match="larger than 1 MB"):
        await _run(server, "async def run(inputs, ctx):\n    return (await ctx.fetch('https://api.x.test/')).image")

    server.reply = lambda request: httpx2.Response(200, content=b"x", headers={"Content-Type": "image/gif"})
    source = "async def run(inputs, ctx):\n    return [(await ctx.fetch('https://api.x.test/')).image for _ in range(4)]"
    with pytest.raises(SandboxError, match="at most 3 images"):
        await _run(server, source)


# --- workers ---------------------------------------------------------------------


_RUNS_WITHOUT_SIGCHLD = """
import asyncio, os, signal
from app.models import CodeToolConfig
from app.tools.sandbox import run_code

source = "async def run(inputs, ctx):\\n    return 1"

async def main():
    for _ in range(3):
        await run_code(CodeToolConfig(source=source), {}, {}, {}, secret_hosts=[])
        # As uvloop does when it starts a process.
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    try:
        os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        print("no children left", flush=True)
    os._exit(0)

asyncio.run(main())
"""


async def test_finished_runs_leave_no_workers():
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", _RUNS_WITHOUT_SIGCHLD, stdout=asyncio.subprocess.PIPE
    )
    out, _ = await asyncio.wait_for(process.communicate(), 30)
    assert out.decode().strip() == "no children left"
