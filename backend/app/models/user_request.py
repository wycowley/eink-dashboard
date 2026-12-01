"""A running agent turn asking the user something in the chat, and waiting for the answer."""

from typing import Annotated, Literal

from pydantic import Field

from .approval import Review
from .common import Model

# What the model gets back. Secrets: "saved" or "approved" (hosts only). Approvals:
# "approved" or "declined". Sign-ins: "approved" (signed in) or "declined" (refused on
# the provider's site).
RequestResult = Literal["saved", "approved", "declined", "cancelled", "timed_out"]


class SecretRequest(Model):
    """The user types a secret into the web app. It never enters the thread."""

    kind: Literal["secret"] = "secret"
    id: str
    connection_id: str
    # The connection's display name, e.g. "WMATA (DC Metro)".
    service: str
    secret_name: str
    # Hosts the user approves sending the secret to.
    hosts: list[str]
    # Plain-language steps to get the key.
    instructions: str
    signup_url: str | None = None
    # The secret is already stored: the user may only approve the hosts.
    has_value: bool = False
    # The stored secret was rejected: the user should enter a new one.
    replacing: bool = False


class ApprovalDetail(Model):
    label: str
    value: str
    # What it was when last approved, if that differs.
    previous: str | None = None


class ApprovalRequest(Model):
    """The user approves or declines something before it happens. Filled in by the
    backend from what it checked, never from the model's own words."""

    kind: Literal["approval"] = "approval"
    id: str
    title: str
    # Plain language: what happens if the user approves.
    summary: str
    details: list[ApprovalDetail] = Field(default_factory=list)
    # Something to check before approving, e.g. a server from a pasted URL.
    warning: str | None = None
    approve_label: str = "Approve"
    # Code to review. A tool's or an automation's approval is recorded when approved.
    review: Review | None = None


class SignInRequest(Model):
    """The user signs in on the provider's own site. The relay brings the browser back
    to `/oauth/callback`, which closes the card."""

    kind: Literal["sign_in"] = "sign_in"
    # The OAuth `state` of this sign-in.
    id: str
    service: str
    url: str


UserRequest = Annotated[
    SecretRequest | ApprovalRequest | SignInRequest, Field(discriminator="kind")
]


class RequestAnswer(Model):
    # Secrets only. Left out to approve new hosts for a secret already stored.
    value: str | None = Field(default=None, min_length=1)
