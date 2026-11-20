"""Sign-ins waiting for the browser to come back through the relay, by OAuth `state`."""

import asyncio
from dataclasses import dataclass


@dataclass(frozen=True)
class Callback:
    """What the provider sent back, as forwarded by the relay."""

    state: str
    code: str | None = None
    iss: str | None = None
    error: str | None = None
    error_description: str | None = None


class OAuthCallbacks:
    def __init__(self) -> None:
        self._waiting: dict[str, asyncio.Future[Callback]] = {}

    def expect(self, state: str) -> asyncio.Future[Callback]:
        future: asyncio.Future[Callback] = asyncio.get_running_loop().create_future()
        self._waiting[state] = future
        return future

    def deliver(self, callback: Callback) -> bool:
        """False if no sign-in is waiting on this `state`: a stale or forged callback."""
        future = self._waiting.pop(callback.state, None)
        if future is None or future.done():
            return False
        future.set_result(callback)
        return True

    def forget(self, state: str) -> None:
        future = self._waiting.pop(state, None)
        if future is not None and not future.done():
            future.cancel()
