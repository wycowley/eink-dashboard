import base64
import json

import httpx2
import pytest

from app.auth import oauth
from app.db import connections, secrets, tools
from app.models import ConnectionCreate
from app.runtime import executor
from app.tools import base
from app.tools.builtin.gmail import GmailTool
from app.tools.builtin.rss import FeedUnreadable, RssTool
from app.tools.builtin.text import plain
from app.tools.sandbox import addresses

REAL_CLIENT = httpx2.AsyncClient

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Daily &amp; News</title>
<item><title>Older</title><link>https://n.test/1</link>
  <pubDate>Mon, 23 Nov 2026 08:00:00 GMT</pubDate>
  <description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description></item>
<item><title>Undated</title><link>https://n.test/2</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
<entry><title>Newest</title><link href="https://b.test/a"/>
  <updated>2026-11-25T12:30:00Z</updated><summary>A long summary that keeps going</summary></entry>
</feed>"""


@pytest.fixture(autouse=True)
def names(monkeypatch):
    """What names resolve to: a public address unless set."""
    found: dict[str, list[str]] = {}

    async def resolve(host, port):
        return found.get(host, ["93.184.216.34"])

    monkeypatch.setattr(addresses, "resolve", resolve)
    return found


def _client(routes: dict[str, httpx2.Response | bytes], seen: list[httpx2.Request] = []):
    def handler(request: httpx2.Request) -> httpx2.Response:
        # Requests go to the checked address; the Host header names the site.
        seen.append(request)
        found = routes.get(str(request.url.copy_with(host=request.headers["host"])))
        if found is None:
            return httpx2.Response(404)
        return found if isinstance(found, httpx2.Response) else httpx2.Response(200, content=found)

    def make(*args, **kwargs):
        return REAL_CLIENT(*args, transport=httpx2.MockTransport(handler), **kwargs)

    return make


def test_plain_strips_html_and_truncates():
    assert plain("<p>a&amp;b</p><script>x()</script>  c") == "a&b c"
    assert plain("abcdefgh", 5) == "abcd…"
    assert plain(None) == ""


async def test_rss_merges_feeds_newest_first(monkeypatch):
    monkeypatch.setattr(
        httpx2, "AsyncClient", _client({"https://n.test/rss": RSS, "https://b.test/atom": ATOM})
    )
    out = await RssTool().run(
        {"urls": ["https://n.test/rss", "https://b.test/atom"], "summary_chars": 10}, {}
    )
    assert [i["title"] for i in out["items"]] == ["Newest", "Older", "Undated"]
    newest, older, undated = out["items"]
    assert newest == {
        "title": "Newest",
        "link": "https://b.test/a",
        "published": "2026-11-25T12:30:00Z",
        "source": "Blog",
        "summary": "A long su…",
    }
    assert (older["source"], older["summary"]) == ("Daily & News", "Hello wor…")
    assert undated["published"] is None
    assert out["errors"] == []


async def test_rss_limit_and_partial_failure(monkeypatch):
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        _client({"https://n.test/rss": RSS, "https://bad.test/": b"<html>not a feed"}),
    )
    out = await RssTool().run(
        {"urls": ["https://n.test/rss", "https://bad.test/", "https://gone.test/"], "limit": 1}, {}
    )
    assert [i["title"] for i in out["items"]] == ["Older"]
    assert out["errors"] == [
        {"url": "https://bad.test/", "error": "not a feed (SAXParseException)"},
        {"url": "https://gone.test/", "error": "HTTP 404"},
    ]


async def _blocked(monkeypatch, url, routes=None):
    seen: list[httpx2.Request] = []
    monkeypatch.setattr(httpx2, "AsyncClient", _client(routes or {}, seen))
    with pytest.raises(FeedUnreadable) as info:
        await RssTool().run({"urls": [url]}, {})
    return str(info.value), seen


@pytest.mark.parametrize("address", ["192.168.1.1", "127.0.0.1", "169.254.169.254", "::1", "10.0.0.5"])
async def test_rss_cant_reach_the_home_network_or_the_dashboard(monkeypatch, names, address):
    names["n.test"] = [address]
    message, seen = await _blocked(monkeypatch, "https://n.test/rss", {"https://n.test/rss": RSS})
    assert "blocked" in message and seen == []


async def test_rss_redirects_are_followed_but_checked(monkeypatch, names):
    names["router.test"] = ["192.168.1.1"]
    moved = httpx2.Response(301, headers={"location": "https://n.test/rss"})
    monkeypatch.setattr(
        httpx2, "AsyncClient", _client({"https://old.test/": moved, "https://n.test/rss": RSS})
    )
    assert (await RssTool().run({"urls": ["https://old.test/"]}, {}))["items"]

    for location in ("http://router.test/", "file:///etc/passwd", "https://a:b@n.test/rss"):
        routes = {"https://old.test/": httpx2.Response(302, headers={"location": location})}
        message, seen = await _blocked(monkeypatch, "https://old.test/", routes)
        assert len(seen) == 1, (location, message)


async def test_rss_relative_redirects_and_loops(monkeypatch):
    routes = {"https://n.test/": httpx2.Response(302, headers={"location": "/rss"}), "https://n.test/rss": RSS}
    monkeypatch.setattr(httpx2, "AsyncClient", _client(routes))
    assert (await RssTool().run({"urls": ["https://n.test/"]}, {}))["items"]
    loop = {"https://n.test/": httpx2.Response(302, headers={"location": "/"})}
    message, seen = await _blocked(monkeypatch, "https://n.test/", loop)
    assert "too many redirects" in message and len(seen) == 6


async def test_rss_a_malformed_host_only_fails_its_own_feed(monkeypatch):
    async def resolve(host, port):
        host.encode("idna")
        return ["93.184.216.34"]

    monkeypatch.setattr(addresses, "resolve", resolve)
    moved = httpx2.Response(302, headers={"location": "https://a..b/"})
    monkeypatch.setattr(
        httpx2, "AsyncClient", _client({"https://old.test/": moved, "https://n.test/rss": RSS})
    )
    out = await RssTool().run({"urls": ["https://old.test/", "https://n.test/rss"]}, {})
    assert out["items"] and out["errors"] == [{"url": "https://old.test/", "error": "couldn't find a..b"}]


async def test_rss_fails_when_every_feed_fails(monkeypatch):
    monkeypatch.setattr(httpx2, "AsyncClient", _client({}))
    with pytest.raises(FeedUnreadable, match="HTTP 404"):
        await RssTool().run({"urls": ["https://gone.test/"]}, {})


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _gmail_routes(seen: list[httpx2.Request]):
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/messages"):
            return httpx2.Response(200, json={"messages": [{"id": "m1"}, {"id": "m2"}], "resultSizeEstimate": 42})
        message_id = path.rsplit("/", 1)[1]
        return httpx2.Response(
            200,
            json={
                "id": message_id,
                "threadId": "t" + message_id,
                "labelIds": ["INBOX", "UNREAD"] if message_id == "m1" else ["INBOX", "STARRED"],
                "snippet": "It&#39;s here",
                "internalDate": "1764246600000",
                "payload": {
                    "mimeType": "multipart/alternative",
                    "headers": [
                        {"name": "From", "value": "Ann Lee <ann@x.test>" if message_id == "m1" else "bob@x.test"},
                        {"name": "Subject", "value": "Hi"},
                    ],
                    "parts": [
                        {"mimeType": "text/html", "body": {"data": _b64("<p>html</p>")}},
                        {"mimeType": "text/plain", "body": {"data": _b64("Plain <text> body")}},
                    ],
                },
            },
        )

    def make(*args, **kwargs):
        return REAL_CLIENT(*args, transport=httpx2.MockTransport(handler), **kwargs)

    return make


async def test_gmail_lists_and_maps_messages(monkeypatch):
    seen: list[httpx2.Request] = []
    monkeypatch.setattr(httpx2, "AsyncClient", _gmail_routes(seen))
    out = await GmailTool().run({"query": "is:unread", "include_body": True}, {"access_token": "tok"})

    assert seen[0].url.params["q"] == "is:unread"
    assert all(r.headers["authorization"] == "Bearer tok" for r in seen)
    assert seen[1].url.params["format"] == "full"
    assert out["estimated_total"] == 42
    first, second = out["messages"]
    assert first == {
        "id": "m1",
        "thread_id": "tm1",
        "from_name": "Ann Lee",
        "from_address": "ann@x.test",
        "subject": "Hi",
        "date": "2025-11-27T12:30:00Z",
        "snippet": "It's here",
        "unread": True,
        "starred": False,
        "important": False,
        "body": "Plain <text> body",
    }
    assert (second["from_name"], second["unread"], second["starred"]) == ("bob@x.test", False, True)


async def test_gmail_without_body_asks_for_metadata_only(monkeypatch):
    seen: list[httpx2.Request] = []
    monkeypatch.setattr(httpx2, "AsyncClient", _gmail_routes(seen))
    out = await GmailTool().run({}, {"access_token": "tok"})
    assert seen[0].url.params["q"] == "in:inbox"
    assert seen[1].url.params["format"] == "metadata"
    assert seen[1].url.params.get_list("metadataHeaders") == ["From", "Subject"]
    assert out["messages"][0]["body"] is None


async def _google(db, scopes):
    conn = await connections.create(
        db, ConnectionCreate(type="oauth", provider="google", display_name="Google (me@x.test)", scopes=scopes)
    )
    await secrets.set(db, conn.id, oauth.TOKENS, json.dumps({"access_token": "tok", "expires_at": None}))
    return conn


async def test_gmail_builtin_is_seeded_without_a_connection(db):
    tool = await tools.get_by_name(db, "gmail_messages")
    assert (tool.kind, tool.secrets, tool.connection_id) == ("builtin", ["access_token"], None)
    assert base.sign_in("gmail_messages") == base.SignIn("google", "gmail")
    rss = await tools.get_by_name(db, "rss_items")
    assert (rss.kind, rss.secrets) == ("builtin", [])


async def test_gmail_needs_a_google_sign_in(db):
    with pytest.raises(executor.ToolError, match="not signed in to Google"):
        await executor.call_tool(db, "gmail_messages", {})


async def test_gmail_needs_gmail_access(db):
    await _google(db, ["openid", "https://www.googleapis.com/auth/calendar.readonly"])
    with pytest.raises(executor.ToolError, match="hasn't allowed gmail access"):
        await executor.call_tool(db, "gmail_messages", {})


async def test_gmail_runs_on_the_google_sign_in(db, monkeypatch):
    await _google(db, ["openid", "https://www.googleapis.com/auth/gmail.readonly"])
    seen: list[httpx2.Request] = []
    monkeypatch.setattr(httpx2, "AsyncClient", _gmail_routes(seen))
    out = await executor.call_tool(db, "gmail_messages", {"max_results": 2})
    assert seen[0].headers["authorization"] == "Bearer tok"
    assert len(out["messages"]) == 2
