"""Recent Gmail messages on the user's Google sign-in (gmail access)."""

import asyncio
import base64
from datetime import datetime, timezone
from email.utils import parseaddr
import html
from typing import Any

import httpx2
from pydantic import Field

from app.auth.oauth import ACCESS_TOKEN
from app.models.common import Model
from app.tools.base import SignIn, register

from .text import plain

_API = "https://gmail.googleapis.com/gmail/v1/users/me"
_HEADERS = ["From", "Subject"]
# Message fetches in flight at once.
_CONCURRENCY = 5


class GmailInput(Model):
    query: str = Field(
        default="in:inbox",
        description="Gmail search, as typed in Gmail's search box, e.g. 'is:unread newer_than:1d' or 'from:boss@work.com'.",
    )
    max_results: int = Field(default=10, ge=1, le=25, description="Most messages to return, newest first.")
    include_body: bool = Field(
        default=False, description="Also return each message's text. Leave off unless the snippet isn't enough."
    )
    body_chars: int = Field(default=1000, ge=1, le=5000, description="Longest body in characters.")


class GmailMessage(Model):
    id: str
    thread_id: str
    from_name: str = Field(description="Sender's display name, or their address if they have none.")
    from_address: str
    subject: str
    date: str = Field(description="When Gmail received it, ISO 8601 UTC.")
    snippet: str = Field(description="Gmail's short preview of the text.")
    unread: bool
    starred: bool
    important: bool
    body: str | None = Field(description="Plain text, only with include_body.")


class GmailOutput(Model):
    messages: list[GmailMessage]
    estimated_total: int = Field(description="Gmail's rough count of all matches, not just those returned.")


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _find_part(part: dict[str, Any], mime: str) -> str | None:
    if part.get("mimeType") == mime and part.get("body", {}).get("data"):
        return _decode(part["body"]["data"])
    for child in part.get("parts") or []:
        if (found := _find_part(child, mime)) is not None:
            return found
    return None


def _body(payload: dict[str, Any], max_chars: int) -> str:
    text = _find_part(payload, "text/plain")
    if text is not None:
        return plain(html.escape(text), max_chars)
    return plain(_find_part(payload, "text/html"), max_chars)


def _message(raw: dict[str, Any], include_body: bool, body_chars: int) -> GmailMessage:
    payload = raw.get("payload") or {}
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers") or []}
    name, address = parseaddr(headers.get("from", ""))
    labels = set(raw.get("labelIds") or [])
    received = datetime.fromtimestamp(int(raw.get("internalDate", 0)) / 1000, tz=timezone.utc)
    return GmailMessage(
        id=raw["id"],
        thread_id=raw.get("threadId", raw["id"]),
        from_name=name or address,
        from_address=address,
        subject=headers.get("subject", "") or "(no subject)",
        date=received.isoformat(timespec="seconds").replace("+00:00", "Z"),
        snippet=html.unescape(raw.get("snippet", "")),
        unread="UNREAD" in labels,
        starred="STARRED" in labels,
        important="IMPORTANT" in labels,
        body=_body(payload, body_chars) if include_body else None,
    )


class GmailTool:
    name = "gmail_messages"
    sign_in = SignIn(provider="google", access="gmail")

    async def run(self, inputs: dict, secrets: dict[str, str]) -> dict:
        data = GmailInput.model_validate(inputs)
        auth = {"Authorization": f"Bearer {secrets[ACCESS_TOKEN]}"}
        async with httpx2.AsyncClient(timeout=15, headers=auth) as client:
            resp = await client.get(f"{_API}/messages", params={"q": data.query, "maxResults": data.max_results})
            resp.raise_for_status()
            listing = resp.json()

            params: dict[str, Any] = (
                {"format": "full"} if data.include_body else {"format": "metadata", "metadataHeaders": _HEADERS}
            )
            limit = asyncio.Semaphore(_CONCURRENCY)

            async def fetch(message_id: str) -> dict[str, Any]:
                async with limit:
                    r = await client.get(f"{_API}/messages/{message_id}", params=params)
                    r.raise_for_status()
                    return r.json()

            ids = [m["id"] for m in listing.get("messages") or []]
            raws = await asyncio.gather(*(fetch(i) for i in ids))

        return GmailOutput(
            messages=[_message(r, data.include_body, data.body_chars) for r in raws],
            estimated_total=listing.get("resultSizeEstimate", len(ids)),
        ).model_dump()


register(GmailTool())
