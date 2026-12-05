"""Serves the built Angular app. Unknown paths get index.html so client-side routes work."""

import logging
import mimetypes
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

log = logging.getLogger(__name__)

BACKEND_PREFIXES = ("api", "render", "oauth")

# Older Pythons (the Pi's) don't know this extension.
mimetypes.add_type("application/manifest+json", ".webmanifest")


def mount(app: FastAPI, dist: Path) -> None:
    root = dist.resolve()
    index = root / "index.html"
    if not index.is_file():
        log.warning("No built frontend at %s; run `npm run build` in frontend/", root)
        return

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path.split("/", 1)[0] in BACKEND_PREFIXES:
            raise HTTPException(404)
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root):
            return FileResponse(file)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
