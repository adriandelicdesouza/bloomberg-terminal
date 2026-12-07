"""Serve the React build (app/web/dist) from the API, in-process (#135).

The API keeps its own port. Files under the build directory are served as they
are; every other non-API path gets ``index.html`` so client routes (``/PORT``,
``/AAPL/SURF/3.2``, ``/SHOP%20CN/VAL``) and reloads work. Anything under
``/api/`` that no route matches stays a JSON 404.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIST = ROOT / "app" / "web" / "dist"


def mount_spa(app: FastAPI, dist: Path = DEFAULT_DIST) -> None:
    """Register the static and SPA-fallback route. Call after the API routers."""
    dist = dist.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = (dist / full_path).resolve() if full_path else dist
        if full_path and candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index, media_type="text/html")
        return JSONResponse(
            status_code=404,
            content={"detail": "web build not present (run npm run build in app/web)"},
        )
