"""Latest items from RSS or Atom feeds on the internet. No key needed."""

import asyncio
import calendar
from datetime import datetime, timezone
from typing import Any

import feedparser
import httpx2
from pydantic import AnyHttpUrl, Field

from app.models.common import Model
from app.tools.base import register
from app.tools.sandbox.connect import Blocked, Failed, parse_url, send

from .text import plain

MAX_FEED_BYTES = 2_000_000
MAX_REDIRECTS = 5
_HEADERS = {
    "User-Agent": "eink-dashboard/0.1 (feed reader)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
}


class RssInput(Model):
    urls: list[AnyHttpUrl] = Field(
        min_length=1, max_length=10, description="Feed URLs (RSS or Atom). Items from several feeds are merged, newest first."
    )
    limit: int = Field(default=10, ge=1, le=50, description="Most items to return in total.")
    summary_chars: int = Field(
        default=200, ge=0, le=2000, description="Longest summary in characters. 0 leaves summaries out."
    )


class RssItem(Model):
    title: str
    link: str | None
    published: str | None = Field(description="ISO 8601 UTC, or null if the feed gives no date.")
    source: str = Field(description="The feed's own title.")
    summary: str = Field(description="Plain text, HTML removed.")


class FeedError(Model):
    url: str
    error: str


class RssOutput(Model):
    items: list[RssItem]
    errors: list[FeedError] = Field(description="Feeds that couldn't be read. The rest still return items.")


class FeedUnreadable(Exception):
    pass


async def _download(client: httpx2.AsyncClient, address: str) -> bytes:
    url = parse_url(address)
    for _ in range(MAX_REDIRECTS + 1):
        # Each redirect is checked like the first address: it could lead anywhere.
        resp = await send(client, "GET", url)
        try:
            if resp.is_redirect:
                url = parse_url(str(url.join(resp.headers.get("location", ""))))
                continue
            if not resp.is_success:
                raise FeedUnreadable(f"HTTP {resp.status_code}")
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_FEED_BYTES:
                    raise FeedUnreadable(f"feed is larger than {MAX_FEED_BYTES // 1_000_000} MB")
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            await resp.aclose()
    raise FeedUnreadable("too many redirects")


def _published(entry: Any) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


def _parse(url: str, body: bytes, summary_chars: int) -> list[tuple[datetime | None, RssItem]]:
    feed = feedparser.parse(body)
    if not feed.entries and feed.bozo:
        raise FeedUnreadable(f"not a feed ({type(feed.bozo_exception).__name__})")
    source = plain(feed.feed.get("title")) or url
    items = []
    for entry in feed.entries:
        when = _published(entry)
        summary = entry.get("summary") or ""
        items.append(
            (
                when,
                RssItem(
                    title=plain(entry.get("title")) or "(untitled)",
                    link=entry.get("link"),
                    published=when.isoformat().replace("+00:00", "Z") if when else None,
                    source=source,
                    summary=plain(summary, summary_chars) if summary_chars else "",
                ),
            )
        )
    return items


class RssTool:
    name = "rss_items"

    async def run(self, inputs: dict, secrets: dict[str, str]) -> dict:
        data = RssInput.model_validate(inputs)
        urls = list(dict.fromkeys(str(u) for u in data.urls))

        async with httpx2.AsyncClient(
            timeout=15, follow_redirects=False, trust_env=False, headers=_HEADERS
        ) as client:
            bodies = await asyncio.gather(*(_download(client, u) for u in urls), return_exceptions=True)

        found: list[tuple[datetime | None, RssItem]] = []
        errors: list[FeedError] = []
        for url, body in zip(urls, bodies):
            try:
                if isinstance(body, BaseException):
                    raise body
                found += await asyncio.to_thread(_parse, url, body, data.summary_chars)
            except (httpx2.HTTPError, httpx2.InvalidURL, FeedUnreadable, Blocked, Failed) as exc:
                errors.append(FeedError(url=url, error=_describe(exc)))

        if errors and len(errors) == len(urls):
            raise FeedUnreadable("; ".join(f"{e.url}: {e.error}" for e in errors))

        # Undated items go last, keeping feed order.
        found.sort(key=lambda pair: pair[0] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        return RssOutput(items=[item for _, item in found[: data.limit]], errors=errors).model_dump()


def _describe(exc: Exception) -> str:
    if isinstance(exc, (FeedUnreadable, Blocked, Failed)):
        return str(exc)
    return type(exc).__name__


register(RssTool())
