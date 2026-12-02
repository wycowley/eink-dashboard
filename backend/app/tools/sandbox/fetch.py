"""The `fetch` that sandboxed code calls. It runs in this process with full network
access, so everything the code asks for is checked here."""

import asyncio
import json
import secrets as random
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx2
from pydantic import Field, ValidationError

from app.models import CodeToolConfig
from app.models.common import Model
from app.tools.images import data_url

from .addresses import Resolver, resolve as resolve_name
from .connect import TIMEOUT_SECONDS, Blocked, Failed, host_of, parse_url, read_bytes, read_text, send

MAX_REQUESTS = 20
MAX_PARALLEL = 4
MAX_REQUEST_CHARS = 256_000
MAX_IMAGE_BYTES = 10_000_000
MAX_IMAGES = 3

# Set by the HTTP client; `host` could also pick a different site on the same server.
_RESERVED_HEADERS = {"host", "connection", "content-length", "transfer-encoding", "upgrade"}

@dataclass
class RequestRecord:
    method: str
    # Secrets appear as `<name>`.
    url: str
    status: int | None = None
    error: str | None = None
    # Names of the secrets it carried.
    secrets: list[str] = field(default_factory=list)


class _Request(Model):
    url: str
    method: str = "GET"
    headers: dict[str, str] = Field(default_factory=dict)
    query: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    # A JSON body, or text.
    json_body: Any = None
    body: str | None = None


class Fetcher:
    """One run's requests. `secret_hosts` are the hosts its secrets may be sent to."""

    def __init__(
        self,
        config: CodeToolConfig,
        secrets: dict[str, str],
        secret_hosts: list[str],
        *,
        resolve: Resolver = resolve_name,
        transport: httpx2.AsyncBaseTransport | None = None,
    ):
        self.records: list[RequestRecord] = []
        # What the code gets instead of each secret. Random, so text the code
        # fetched can't contain one and have the secret filled into it.
        self.markers = {name: f"SECRET_{random.token_hex(16)}" for name in secrets}
        # Fetched images by the stand-in the code gets. Their bytes never enter the sandbox.
        self.images: dict[str, str] = {}
        self._config = config
        self._secrets = secrets
        self._secret_hosts = secret_hosts
        self._resolve = resolve
        self._client = httpx2.AsyncClient(
            timeout=TIMEOUT_SECONDS, follow_redirects=False, trust_env=False, transport=transport
        )
        self._slots = asyncio.Semaphore(MAX_PARALLEL)
        self._tasks: set[asyncio.Task] = set()
        self._closed = False

    async def close(self) -> None:
        """Stops requests still running: Monty leaves them going when a run ends early."""
        self._closed = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._client.aclose()

    async def fetch(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Called by the sandbox with one JSON string. Raises only builtin exceptions
        with scrubbed messages, since the code sees them."""
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            return await self._fetch(*args, **kwargs)
        except Blocked as exc:
            raise PermissionError(self.scrub(str(exc))) from None
        except Exception as exc:
            message = str(exc) if isinstance(exc, Failed) else type(exc).__name__
            raise OSError(self.scrub(message)) from None
        finally:
            self._tasks.discard(task)

    async def _fetch(self, payload: Any = None, *extra: Any, **kwargs: Any) -> dict[str, Any]:
        if self._closed:
            raise Blocked("the run is over")
        if len(self.records) >= MAX_REQUESTS:
            raise Blocked(f"a run can make at most {MAX_REQUESTS} requests")
        record = RequestRecord("?", "?")
        self.records.append(record)
        try:
            request = _parse(payload)
            record.method = request.method[:10]
            record.url = self.scrub(_display_url(request))[:500]
            async with self._slots:
                return await self._send(request, record)
        except Exception as exc:
            known = isinstance(exc, (Blocked, Failed))
            record.error = self.scrub(str(exc) if known else type(exc).__name__)[:300]
            raise

    async def _send(self, request: _Request, record: RequestRecord) -> dict[str, Any]:
        if request.method not in self._config.methods:
            raise Blocked(f"{request.method} isn't one of this tool's methods")
        # Hosts are checked before any secret is filled in.
        url = parse_url(request.url)
        hostname, host = host_of(url)
        if host not in self._config.hosts:
            raise Blocked(f"{host} isn't one of this tool's hosts")
        record.secrets = self._check_secrets(request, host, url.scheme)

        filled = parse_url(self._fill(request.url, encode=True))
        if host_of(filled) != (hostname, host):
            raise Blocked("a secret can't change the URL's host")
        query = {k: self._fill(v) for k, v in request.query.items() if v is not None}
        url = filled.copy_merge_params(query) if query else filled
        headers = {k: self._fill(v) for k, v in request.headers.items()}
        _check_headers(headers)
        content: dict[str, Any] = {}
        if request.json_body is not None:
            content["json"] = self._fill(request.json_body)
        elif request.body is not None:
            content["content"] = self._fill(request.body)

        response = await send(
            self._client,
            request.method,
            url,
            headers=headers,
            allow_local=self._config.allow_local,
            https_unless_local=bool(record.secrets),
            resolve=self._resolve,
            **content,
        )
        try:
            record.status = response.status_code
            return await self._response(response)
        finally:
            await response.aclose()

    def _check_secrets(self, request: _Request, host: str, scheme: str) -> list[str]:
        """The secrets the request uses. Raises if it may not."""
        places = {
            "headers": list(request.headers.values()),
            "header names": list(request.headers),
            "url": request.url,
            "query": request.query,
            "body": [request.json_body, request.body],
        }
        used: set[str] = set()
        for place, value in places.items():
            names = self._names_in(value)
            if names and place not in ("headers", *self._config.secret_places):
                raise Blocked(f"this tool may not send secrets in the {place}: {', '.join(sorted(names))}")
            used |= names
        if used and host not in self._secret_hosts:
            raise Blocked(f"{', '.join(sorted(used))} may not be sent to {host}")
        if used and scheme != "https" and not self._config.allow_local:
            raise Blocked("secrets may only be sent over https")
        return sorted(used)

    def _names_in(self, value: Any) -> set[str]:
        """The secrets whose markers are anywhere in `value`."""
        if isinstance(value, dict):
            return self._names_in([*value.keys(), *value.values()])
        if isinstance(value, list):
            return set().union(*(self._names_in(v) for v in value))
        if isinstance(value, str):
            return {name for name, marker in self.markers.items() if marker in value}
        return set()

    async def _response(self, response: httpx2.Response) -> dict[str, Any]:
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        image = None
        if mime.startswith("image/") and response.is_success:
            if len(self.images) >= MAX_IMAGES:
                raise Blocked(f"a run can fetch at most {MAX_IMAGES} images")
            image = f"IMAGE_{random.token_hex(16)}"
            self.images[image] = data_url(mime, await read_bytes(response, MAX_IMAGE_BYTES))
            text = ""
        else:
            text = self.scrub(await read_text(response))
        return {
            "status": response.status_code,
            "headers": {
                k.lower(): self.scrub(v) for k, v in response.headers.items() if k.lower() != "set-cookie"
            },
            "text": text,
            "image": image,
        }

    def fill_images(self, value: Any) -> Any:
        """`value` with each image stand-in replaced by its data URL."""
        if isinstance(value, dict):
            return {k: self.fill_images(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.fill_images(v) for v in value]
        if isinstance(value, str):
            return self.images.get(value, value)
        return value

    def _fill(self, value: Any, *, encode: bool = False) -> Any:
        """`value` with markers replaced by their secrets."""
        if isinstance(value, dict):
            return {self._fill(k): self._fill(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._fill(v) for v in value]
        if isinstance(value, str):
            for name, marker in self.markers.items():
                secret = self._secrets[name]
                value = value.replace(marker, quote(secret, safe="") if encode else secret)
        return value

    def scrub(self, text: str) -> str:
        """Without secrets, however an API might echo them, and with readable markers."""
        for secret in sorted(self._secrets.values(), key=len, reverse=True):
            for form in {secret, quote(secret, safe=""), json.dumps(secret)[1:-1]}:
                if form:
                    text = text.replace(form, "***")
        for name, marker in self.markers.items():
            text = text.replace(marker, f"<{name}>")
        return text

    def scrub_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {self.scrub(k): self.scrub_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.scrub_value(v) for v in value]
        return self.scrub(value) if isinstance(value, str) else value


def _parse(payload: Any) -> _Request:
    if not isinstance(payload, str) or len(payload) > MAX_REQUEST_CHARS:
        raise Blocked(f"a request must be text of at most {MAX_REQUEST_CHARS} characters")
    try:
        request = _Request.model_validate_json(payload)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3])
        raise Blocked(f"bad request: {problems}") from None
    request.method = request.method.upper()
    return request


def _display_url(request: _Request) -> str:
    try:
        query = {k: v for k, v in request.query.items() if v is not None}
        url = httpx2.URL(request.url)
        return str(url.copy_merge_params(query) if query else url)
    except (httpx2.InvalidURL, ValueError):
        return request.url


def _check_headers(headers: dict[str, str]) -> None:
    for name, value in headers.items():
        if name.lower() in _RESERVED_HEADERS:
            raise Blocked(f"the {name} header can't be set")
        if any(c in name + value for c in "\r\n\0"):
            raise Blocked("headers can't contain line breaks")
