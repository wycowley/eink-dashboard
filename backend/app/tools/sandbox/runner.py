"""Runs one code tool in a fresh Monty worker process.

The code defines `async def run(inputs, ctx)` and returns JSON. `ctx.fetch(url, ...)`
makes a request (an image comes back as a stand-in, swapped for its data URL in the
output) and `ctx.secrets[name]` is a random marker that `fetch` swaps for the
secret. Nothing else reaches outside.
"""

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pydantic_monty as monty

from app.models import CodeToolConfig
from app.tools.schema import with_defaults

from .fetch import Fetcher, RequestRecord

# The whole run, including waiting for responses.
RUN_TIMEOUT_SECONDS = 40.0
MAX_MEMORY_BYTES = 48_000_000
MAX_OUTPUT_CHARS = 256_000
MAX_LOG_CHARS = 10_000
# Only counts time the code is executing.
_LIMITS: monty.ResourceLimits = {
    "max_memory": MAX_MEMORY_BYTES,
    "max_feed_duration_secs": 5.0,
    "max_recursion_depth": 200,
    "max_suspensions": 200,
}
# One stretch of execution, in case the worker itself hangs.
_TURN_TIMEOUT_SECONDS = 10.0

_slots = asyncio.Semaphore(2)

# Everything crosses the boundary as JSON text made inside the sandbox, under its
# memory limit: a small nested value could otherwise grow huge while we convert it.
_PRELUDE = '''
import json as _json

class _Response:
    def __init__(self, data):
        self.status = data["status"]
        self.ok = 200 <= data["status"] < 300
        self.headers = data["headers"]
        self.text = data["text"]
        self.image = data["image"]

    def json(self):
        return _json.loads(self.text)

class _Context:
    def __init__(self, secrets):
        self.secrets = secrets

    async def fetch(self, url, *, method="GET", headers=None, query=None, json=None, body=None):
        request = {"url": url, "method": method, "headers": headers or {}, "query": query or {},
                   "json_body": json, "body": body}
        return _Response(await _host_fetch(_json.dumps(request)))

_ctx = _Context(_secrets)
'''
_CALL = "_json.dumps(await run(_inputs, _ctx))"
# Monty's name for the second thing it runs: the tool's source.
_SOURCE_FILE = "<python-input-1>"


@dataclass
class SandboxResult:
    output: Any
    requests: list[RequestRecord]
    # What the code printed.
    logs: str


class SandboxError(Exception):
    """The run failed. The message has secrets scrubbed out."""

    def __init__(self, message: str, requests: list[RequestRecord] | None = None, logs: str = ""):
        super().__init__(message)
        self.requests = requests or []
        self.logs = logs


class _Logs:
    def __init__(self) -> None:
        self.text = ""

    def write(self, _stream: str, text: str) -> None:
        self.text += text[: MAX_LOG_CHARS - len(self.text)]


async def run_code(
    config: CodeToolConfig,
    input_schema: dict[str, Any],
    inputs: dict[str, Any],
    secrets: dict[str, str],
    *,
    secret_hosts: list[str],
    **fetch_options: Any,
) -> SandboxResult:
    """Raises SandboxError. `fetch_options` go to `Fetcher` (tests)."""
    async with _slots:
        fetcher = Fetcher(config, secrets, secret_hosts, **fetch_options)
        logs = _Logs()
        try:
            async with asyncio.timeout(RUN_TIMEOUT_SECONDS):
                raw = await _execute(config.source, with_defaults(inputs, input_schema), fetcher, logs)
            output = _parse_output(raw)
        except TimeoutError:
            message = f"took longer than {RUN_TIMEOUT_SECONDS:g} seconds"
        except monty.MontyCrashedError:
            message = "the code used too much memory or time and was stopped"
        except monty.MontyError as exc:
            message = f"{exc}{_location(exc)}"
        except _BadOutput as exc:
            message = str(exc)
        except (OSError, RuntimeError) as exc:
            message = f"the sandbox couldn't run: {exc}"
        else:
            output = fetcher.fill_images(fetcher.scrub_value(output))
            return SandboxResult(output, fetcher.records, fetcher.scrub(logs.text))
        finally:
            await fetcher.close()
    raise SandboxError(fetcher.scrub(message)[:2000], fetcher.records, fetcher.scrub(logs.text))


async def _execute(source: str, inputs: dict[str, Any], fetcher: Fetcher, logs: _Logs) -> Any:
    offset = datetime.now().astimezone().utcoffset()
    # A pool per run, so no worker is reused: one that was broken into could see the next run.
    # No max_checkouts_per_worker: recycled workers can stay as zombies, but closing the
    # pool waits for them.
    async with monty.AsyncMonty(
        min_processes=1,
        max_processes=1,
        max_checkouts_per_worker=None,
        request_timeout=_TURN_TIMEOUT_SECONDS,
    ) as pool:
        async with pool.checkout(
            limits=_LIMITS,
            os_policy={"timezone": {"offset_seconds": int(offset.total_seconds())}},
        ) as session:
            await session.feed_run(
                _PRELUDE, inputs={"_secrets": fetcher.markers}, print_callback=logs.write
            )
            await session.feed_run(source, print_callback=logs.write)
            return await session.feed_run(
                _CALL,
                inputs={"_inputs": inputs},
                external_lookup={"_host_fetch": fetcher.fetch},
                print_callback=logs.write,
            )


class _BadOutput(Exception):
    pass


def _parse_output(raw: Any) -> Any:
    if not isinstance(raw, str):
        raise _BadOutput("run() must return JSON")
    if len(raw) > MAX_OUTPUT_CHARS:
        raise _BadOutput(f"the result is larger than {MAX_OUTPUT_CHARS} characters; return only what's needed")
    try:
        return json.loads(raw, parse_constant=_not_json)
    except (ValueError, RecursionError) as exc:
        raise _BadOutput(f"run() must return JSON: {exc}") from None


def _not_json(constant: str) -> Any:
    raise ValueError(f"{constant} isn't allowed")


def _location(exc: monty.MontyError) -> str:
    """Where in the tool's source it failed, e.g. " (line 3)"."""
    if not isinstance(exc, monty.MontyRuntimeError):
        return ""
    lines = [frame.line for frame in exc.traceback() if frame.filename == _SOURCE_FILE]
    return f" (line {lines[-1]})" if lines else ""
