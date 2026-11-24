"""`start_oauth`: the user signs in to one of the project's OAuth providers, and its
http tools can then send the access token. The sign-in page itself is the user's
consent, so there is no approval card first."""

import asyncio
from typing import Any

from pydantic import Field

from app.auth import oauth, providers
from app.db import connections
from app.models import SignInRequest
from app.models.common import Model

from .base import AgentTool, ToolContext


class StartOAuthInput(Model):
    provider: str = Field(description="One of: " + ", ".join(providers.PROVIDERS))
    access: list[str] = Field(
        min_length=1,
        description="What to ask the user to allow, by name, e.g. [\"calendar\"]. "
        "list_integrations shows each provider's names.",
    )


def describe() -> list[dict[str, Any]]:
    """The providers the agent can offer, for `list_integrations`."""
    return [
        {
            "provider": p.id,
            "name": p.name,
            "available": p.client() is not None,
            "access": {name: a.description for name, a in p.access.items()},
            "api_hosts": list(p.api_hosts),
        }
        for p in providers.PROVIDERS.values()
    ]


def _usage(connection, provider: providers.OAuthProvider) -> dict[str, Any]:
    return {
        "connection_id": connection.id,
        "account": connection.display_name,
        "access": provider.access_granted(connection.scopes),
        "api_hosts": connection.allowed_hosts,
        "how_to_use": (
            f'In http tools: connection_id "{connection.id}", secrets ["{oauth.ACCESS_TOKEN}"], '
            f'header "Authorization": "Bearer {{secret:{oauth.ACCESS_TOKEN}}}". '
            "The token is refreshed for you."
        ),
    }


async def _start(ctx: ToolContext, data: StartOAuthInput) -> dict[str, Any]:
    provider = providers.get(data.provider)
    if provider is None:
        raise ValueError(f"no provider {data.provider!r}; choose from {list(providers.PROVIDERS)}")
    if provider.client() is None:
        return {"result": "not_available", "error": f"This dashboard has no {provider.name} sign-in set up."}
    scopes = provider.scopes_for(data.access)

    existing = await connections.get_by_provider(ctx.db, provider.id)
    if existing is not None and existing.type != "oauth":
        existing = None
    if (
        existing is not None
        and existing.status == "connected"
        and set(data.access) <= set(provider.access_granted(existing.scopes))
    ):
        return {"result": "already_connected", **_usage(existing, provider)}

    if ctx.ask_user is None or ctx.oauth_callbacks is None or not (ctx.relay_url and ctx.origin):
        return {"result": "needs_sign_in", "error": "the user has to open the dashboard's web app to sign in"}
    pending = oauth.start(
        provider,
        scopes,
        relay_url=ctx.relay_url,
        origin=ctx.origin,
        granted=existing.scopes if existing else [],
    )
    callback = ctx.oauth_callbacks.expect(pending.state)
    card = asyncio.create_task(
        ctx.ask_user(SignInRequest(id=pending.state, service=provider.name, url=pending.url))
    )
    await asyncio.wait({callback, card}, return_when=asyncio.FIRST_COMPLETED)
    if not callback.done():
        ctx.oauth_callbacks.forget(pending.state)
        return {"result": card.result()}
    # The callback route closes the card.
    await card
    answer = callback.result()
    if answer.error or not answer.code:
        return {"result": "declined", "error": answer.error_description or answer.error or "no code"}

    try:
        connection = await oauth.complete(ctx.db, pending, answer.code)
    except (oauth.OAuthError, oauth.ReauthNeeded) as exc:
        return {"result": "failed", "error": f"{provider.name} refused the sign-in: {exc}"[:500]}
    out = {"result": "connected", **_usage(connection, provider)}
    if missing := [a for a in data.access if a not in out["access"]]:
        out["not_allowed"] = missing
    return out


START_OAUTH = AgentTool(
    name="start_oauth",
    description=(
        "Ask the user to sign in to a provider (Google) and allow "
        "the listed access. Shows a sign-in button in the chat and waits. You never see "
        "tokens. Asking again with more access keeps what was allowed before. Returns "
        "result: connected or already_connected (with connection_id, the access allowed "
        "and how to use the token in http tools), declined, cancelled, timed_out, "
        "not_available, needs_sign_in or failed. `not_allowed` lists access the user "
        "unticked on the provider's page."
    ),
    input_model=StartOAuthInput,
    handler=_start,
)
