"""Where the OAuth relay sends the browser back after a sign-in. Not under /api: the
user's browser lands here, so it answers with a small page."""

from html import escape

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.auth.callbacks import Callback, OAuthCallbacks
from app.auth.mcp import CALLBACK_PATH

from .deps import Turns

router = APIRouter(tags=["oauth"])

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:28rem;margin:20vh auto;padding:0 1rem;line-height:1.5;color-scheme:light dark}}</style>
</head><body><h1>{title}</h1><p>{message}</p></body></html>"""


def _page(title: str, message: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(title=escape(title), message=escape(message)),
        status_code=status,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.get(CALLBACK_PATH, response_class=HTMLResponse)
async def oauth_callback(
    request: Request,
    turns: Turns,
    state: str = "",
    code: str | None = None,
    iss: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> HTMLResponse:
    callbacks: OAuthCallbacks = request.app.state.oauth_callbacks
    callback = Callback(state, code, iss, error, error_description)
    if not state or not callbacks.deliver(callback):
        return _page(
            "This sign-in has expired",
            "Go back to your dashboard and start the sign-in again.",
            400,
        )
    turns.close_sign_in(state, signed_in=bool(code) and not error)
    if error or not code:
        return _page("Sign-in didn't finish", "You can close this tab and go back to your dashboard.")
    return _page("You're signed in", "You can close this tab and go back to your dashboard.")
