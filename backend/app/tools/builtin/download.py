"""Downloads from URLs we didn't choose, following redirects only to allowed places."""

import httpx2

from app.tools.sandbox.connect import parse_url, send

MAX_REDIRECTS = 5


class Unreadable(Exception):
    pass


async def download(client: httpx2.AsyncClient, address: str, max_bytes: int) -> bytes:
    """`client` must not follow redirects itself."""
    url = parse_url(address)
    for _ in range(MAX_REDIRECTS + 1):
        # Each redirect is checked like the first address: it could lead anywhere.
        resp = await send(client, "GET", url)
        try:
            if resp.is_redirect:
                url = parse_url(str(url.join(resp.headers.get("location", ""))))
                continue
            if not resp.is_success:
                raise Unreadable(f"HTTP {resp.status_code}")
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise Unreadable(f"larger than {max_bytes // 1_000_000} MB")
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            await resp.aclose()
    raise Unreadable("too many redirects")
