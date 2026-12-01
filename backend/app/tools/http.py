"""Runs declarative `http` tools: fill placeholders, send one request, pick the result.

`{name}` is filled from inputs and `{secret:name}` from secrets. A string that is
only `{name}` takes the input's value as is (a number stays a number); a query
parameter or header whose input is missing is left out.
"""

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx2

from app.models import HttpToolConfig

PLACEHOLDER = re.compile(r"\{(secret:)?([A-Za-z_][A-Za-z0-9_]*)\}")

TIMEOUT_SECONDS = 20.0
MAX_RESPONSE_BYTES = 2_000_000
MAX_ERROR_BODY_CHARS = 500


class HttpToolError(Exception):
    """The definition, the inputs or the response is unusable. `status` is set
    when the server answered."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class HttpResponse:
    status: int
    # Parsed JSON, or the text if the body isn't JSON.
    body: Any


class _Missing(Exception):
    pass


def placeholders(value: Any) -> tuple[set[str], set[str]]:
    """The input and secret names a config value refers to."""
    inputs: set[str] = set()
    secrets: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, str):
            for is_secret, name in PLACEHOLDER.findall(v):
                (secrets if is_secret else inputs).add(name)
        elif isinstance(v, dict):
            for k, item in v.items():
                walk(k)
                walk(item)
        elif isinstance(v, list):
            for item in v:
                walk(item)

    walk(value)
    return inputs, secrets


def _fill(template: str, inputs: dict[str, Any], secrets: dict[str, str], encode: bool) -> Any:
    whole = PLACEHOLDER.fullmatch(template)
    if whole and not whole.group(1):
        if inputs.get(whole.group(2)) is None:
            raise _Missing(whole.group(2))
        if not encode:
            return inputs[whole.group(2)]

    def replace(match: re.Match) -> str:
        is_secret, name = match.group(1), match.group(2)
        source = secrets if is_secret else inputs
        if source.get(name) is None:
            if is_secret:
                raise HttpToolError(f"secret {name!r} isn't available to this tool")
            raise _Missing(name)
        value = source[name]
        text = value if isinstance(value, str) else json.dumps(value)
        return quote(text, safe="") if encode else text

    return PLACEHOLDER.sub(replace, template)


def _fill_body(value: Any, inputs: dict[str, Any], secrets: dict[str, str]) -> Any:
    if isinstance(value, str):
        return _fill(value, inputs, secrets, encode=False)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            try:
                out[k] = _fill_body(v, inputs, secrets)
            except _Missing:
                continue
        return out
    if isinstance(value, list):
        return [_fill_body(v, inputs, secrets) for v in value]
    return value


def _fill_optional(
    items: dict[str, str], inputs: dict[str, Any], secrets: dict[str, str]
) -> dict[str, str]:
    out = {}
    for key, template in items.items():
        try:
            value = _fill(template, inputs, secrets, encode=False)
        except _Missing:
            continue
        out[key] = value if isinstance(value, str) else json.dumps(value)
    return out


def with_defaults(inputs: dict[str, Any], input_schema: dict[str, Any]) -> dict[str, Any]:
    filled = dict(inputs)
    for name, schema in (input_schema.get("properties") or {}).items():
        if filled.get(name) is None and isinstance(schema, dict) and "default" in schema:
            filled[name] = schema["default"]
    return filled


def host_of(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise HttpToolError(f"{url!r} is not an http(s) URL")
    return parts.hostname + (f":{parts.port}" if parts.port else "")


def pick(body: Any, path: str | None) -> Any:
    """Follow a dotted path like "data.items" or "results.0.name"."""
    if not path:
        return body
    value = body
    for part in path.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.lstrip("-").isdigit() and -len(value) <= int(part) < len(value):
            value = value[int(part)]
        else:
            raise HttpToolError(f"response_path {path!r}: no {part!r} in the response")
    return value


async def read_text(response: httpx2.Response) -> str:
    """The body of a streamed response, up to MAX_RESPONSE_BYTES."""
    chunks, size = [], 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            raise HttpToolError("the response is larger than 2 MB", response.status_code)
        chunks.append(chunk)
    return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")


async def send(
    config: HttpToolConfig,
    inputs: dict[str, Any],
    secrets: dict[str, str],
    *,
    allowed_hosts: list[str] | None,
) -> HttpResponse:
    """Send the request; any status comes back. `allowed_hosts` is required when
    there are secrets: they are only sent to those hosts."""
    try:
        url = _fill(config.url, inputs, secrets, encode=True)
    except _Missing as missing:
        raise HttpToolError(f"missing input {missing}") from None
    host = host_of(url)
    if secrets and host not in (allowed_hosts or []):
        allowed = ", ".join(allowed_hosts or []) or "none"
        raise HttpToolError(
            f"this connection's secrets may only be sent to: {allowed}; not to {host}"
        )
    request: dict[str, Any] = {
        "params": _fill_optional(config.query, inputs, secrets),
        "headers": _fill_optional(config.headers, inputs, secrets),
    }
    if config.body is not None:
        body = _fill_body(config.body, inputs, secrets)
        if isinstance(body, str):
            request["content"] = body
        else:
            request["json"] = body

    async with httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
        async with client.stream(config.method, url, **request) as response:
            if response.is_redirect:
                raise HttpToolError(
                    f"the server redirected to {response.headers.get('location')}; "
                    "use that URL instead",
                    response.status_code,
                )
            raw = await read_text(response)
            status = response.status_code
    try:
        parsed: Any = json.loads(raw)
    except json.JSONDecodeError:
        parsed = raw
    return HttpResponse(status, parsed)


async def run(
    config: HttpToolConfig,
    input_schema: dict[str, Any],
    inputs: dict[str, Any],
    secrets: dict[str, str],
    *,
    allowed_hosts: list[str] | None,
) -> Any:
    """Raises HttpToolError for a non-2xx status."""
    response = await send(
        config, with_defaults(inputs, input_schema), secrets, allowed_hosts=allowed_hosts
    )
    if not 200 <= response.status < 300:
        body = response.body if isinstance(response.body, str) else json.dumps(response.body)
        raise HttpToolError(
            f"HTTP {response.status}: {body[:MAX_ERROR_BODY_CHARS]}", response.status
        )
    return pick(response.body, config.response_path)


def infer_schema(value: Any, depth: int = 0) -> dict[str, Any]:
    """A JSON Schema sketch of a sample value, for a tool's output schema."""
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    if isinstance(value, str):
        return {"type": "string"}
    if value is None:
        return {}
    if depth >= 4:
        return {"type": "object" if isinstance(value, dict) else "array"}
    if isinstance(value, list):
        return {"type": "array", "items": infer_schema(value[0], depth + 1)} if value else {"type": "array"}
    return {
        "type": "object",
        "properties": {k: infer_schema(v, depth + 1) for k, v in list(value.items())[:40]},
    }
