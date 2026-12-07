"""FastAPI application for the platform API (#112).

Write protection is the same policy as the terminal's (``app.api.auth``, #25):
every non-GET request under ``/api/`` needs the token, a direct trusted-LAN
connection, or Cloudflare Access.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import auth
from app.api.routers import econ, instruments, marks, pf, pred, rates, trades, wl


def create_app(session_factory=None) -> FastAPI:
    app = FastAPI(title="Platform API", version="0.1.0")
    app.state.session_factory = session_factory

    @app.middleware("http")
    async def write_guard(request: Request, call_next):
        client = request.client.host if request.client else None
        ok, reason = auth.check(
            request.method, request.url.path, client, request.headers
        )
        if not ok:
            return JSONResponse(
                status_code=401, content={"code": "auth_required", "reason": reason}
            )
        return await call_next(request)

    for module in (pf, trades, instruments, marks, rates, econ, pred, wl):
        app.include_router(module.router)
    return app


app = create_app()
