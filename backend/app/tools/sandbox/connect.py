"""Sends a request to a URL we didn't choose, without letting it reach this machine or,
unless allowed, the local network."""

from typing import Any

import httpx2

from . import addresses
from .addresses import Resolver


class Blocked(Exception):
    """The request isn't allowed."""


class Failed(Exception):
    """The request was allowed but didn't work."""


TIMEOUT_SECONDS = 20.0
MAX_RESPONSE_BYTES = 2_000_000


async def read_bytes(response: httpx2.Response, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    """The body of a streamed response, up to `max_bytes`."""
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > max_bytes:
            raise Failed(f"the response is larger than {max_bytes // 1_000_000} MB")
        chunks.append(chunk)
    return b"".join(chunks)


async def read_text(response: httpx2.Response) -> str:
    """The body of a streamed response, up to MAX_RESPONSE_BYTES."""
    return (await read_bytes(response)).decode(response.encoding or "utf-8", errors="replace")


def host_of(url: httpx2.URL) -> tuple[str, str]:
    """The host name, and the host with any unusual port."""
    name = url.raw_host.decode("ascii").lower()
    return name, name + (f":{url.port}" if url.port else "")


def parse_url(text: str) -> httpx2.URL:
    try:
        url = httpx2.URL(text)
    except (httpx2.InvalidURL, ValueError):
        raise Blocked("that isn't a valid URL") from None
    if url.scheme not in ("http", "https") or not url.host:
        raise Blocked("the URL must start with http:// or https://")
    if url.userinfo:
        raise Blocked("the URL can't contain a user name or password")
    return url


async def send(
    client: httpx2.AsyncClient,
    method: str,
    url: httpx2.URL,
    *,
    headers: dict[str, str] | None = None,
    allow_local: bool = False,
    https_unless_local: bool = False,
    resolve: Resolver | None = None,
    **content: Any,
) -> httpx2.Response:
    """A streamed response the caller must close. `client` must not follow redirects
    or use a proxy, which would skip the check."""
    name, host = host_of(url)
    found = await _addresses(name, url, allow_local, resolve or addresses.resolve)
    if https_unless_local and url.scheme != "https":
        if any(addresses.blocked_reason(a, allow_local=False) is None for a in found):
            raise Blocked("secrets may only be sent over https, except to local devices")
    for address in found:
        # Connects to the address that was checked: looking the name up again could
        # give a different one.
        request = client.build_request(
            method,
            url.copy_with(host=address),
            headers={**(headers or {}), "Host": host},
            extensions={"sni_hostname": name} if url.scheme == "https" else {},
            **content,
        )
        try:
            return await client.send(request, stream=True, follow_redirects=False)
        except (httpx2.ConnectError, httpx2.ConnectTimeout):
            continue
    raise Failed(f"couldn't connect to {host}")


async def _addresses(
    name: str, url: httpx2.URL, allow_local: bool, resolve: Resolver
) -> list[str]:
    try:
        found = await resolve(name, url.port or (443 if url.scheme == "https" else 80))
    except (OSError, UnicodeError):
        raise Failed(f"couldn't find {name}") from None
    for address in found:
        if reason := addresses.blocked_reason(address, allow_local=allow_local):
            raise Blocked(f"{name} is blocked: {reason}")
    # IPv4 first: many home networks have no working IPv6.
    return sorted(found, key=lambda address: ":" in address)[:3]
