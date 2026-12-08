"""The OAuth providers this project has registered an app with. Defined in code, not
SQLite: adding one means registering an app with the relay as its redirect URI, so the
agent can't add or change them. Client ids and secrets come from settings
(`EINK_OAUTH_CLIENTS`); a provider without one can't be signed in to.

Endpoints and scopes are from each provider's docs; check them again before relying on
a provider that hasn't been tried against the real service.
"""

from dataclasses import dataclass, field
from app.config import OAuthClient, get_settings


@dataclass(frozen=True)
class Access:
    """One thing the agent can ask the user to allow, e.g. reading their calendar."""

    scopes: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class OAuthProvider:
    id: str
    name: str
    authorize_url: str
    token_url: str
    # By the name the agent asks for, e.g. "calendar".
    access: dict[str, Access]
    # Where its access token may be sent.
    api_hosts: tuple[str, ...]
    # Requested on every sign-in, e.g. what reading the account's name needs.
    base_scopes: tuple[str, ...] = ()
    pkce: bool = True
    authorize_params: dict[str, str] = field(default_factory=dict)
    # Read after sign-in to name the connection, e.g. "Google (me@gmail.com)".
    account_url: str | None = None
    account_field: str | None = None

    def client(self) -> OAuthClient | None:
        return get_settings().oauth_clients.get(self.id)

    def scopes_for(self, names: list[str]) -> list[str]:
        unknown = [n for n in names if n not in self.access]
        if unknown:
            raise ValueError(
                f"{self.name} has no access called {unknown}; choose from {list(self.access)}"
            )
        return [s for n in names for s in self.access[n].scopes]

    def access_granted(self, scopes: list[str]) -> list[str]:
        return [n for n, a in self.access.items() if set(a.scopes) <= set(scopes)]


GOOGLE = OAuthProvider(
    id="google",
    name="Google",
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",
    access={
        "calendar": Access(
            ("https://www.googleapis.com/auth/calendar.readonly",),
            "Read Google Calendar events and calendars (Calendar API v3, www.googleapis.com/calendar/v3).",
        ),
        "calendar_edit": Access(
            ("https://www.googleapis.com/auth/calendar.events",),
            "Create, change and delete Google Calendar events (Calendar API v3, www.googleapis.com/calendar/v3).",
        ),
        "gmail": Access(
            ("https://www.googleapis.com/auth/gmail.readonly",),
            "Read Gmail messages and labels (Gmail API v1, gmail.googleapis.com/gmail/v1).",
        ),
        "tasks": Access(
            ("https://www.googleapis.com/auth/tasks.readonly",),
            "Read Google Tasks lists and tasks (Tasks API v1, tasks.googleapis.com/tasks/v1).",
        ),
        "tasks_edit": Access(
            ("https://www.googleapis.com/auth/tasks",),
            "Create, change, complete and delete Google Tasks (Tasks API v1, tasks.googleapis.com/tasks/v1).",
        ),
        "drive": Access(
            ("https://www.googleapis.com/auth/drive.readonly",),
            "Read Google Drive files and their contents (Drive API v3, www.googleapis.com/drive/v3).",
        ),
    },
    api_hosts=("www.googleapis.com", "gmail.googleapis.com", "tasks.googleapis.com"),
    base_scopes=("openid", "email"),
    # A refresh token on every sign-in, and earlier grants kept when adding access.
    authorize_params={"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"},
    account_url="https://openidconnect.googleapis.com/v1/userinfo",
    account_field="email",
)

PROVIDERS: dict[str, OAuthProvider] = {p.id: p for p in (GOOGLE,)}


def get(provider_id: str) -> OAuthProvider | None:
    return PROVIDERS.get(provider_id)
