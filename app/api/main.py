"""FastAPI application for the platform API (#112).

Write protection is the same policy as the terminal's (``app.api.auth``, #25):
every non-GET request under ``/api/`` needs the token, a direct trusted-LAN
connection, or Cloudflare Access.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import auth
from app.api.mcp import mount_mcp
from app.api.routers import (
    ai,
    alerts,
    calendar,
    comps,
    econ,
    forex,
    fx_rate,
    geo,
    instruments,
    jobs,
    market_data,
    markets,
    marks,
    news,
    opay,
    options,
    pf,
    pf_holdings,
    pf_rebalance,
    pf_statistics,
    pf_views,
    pred,
    rates,
    sec,
    surface,
    system,
    trades,
    val,
    val_export,
    val_scenarios,
    val_statements,
    vols,
    wl,
)
from app.api.spa import DEFAULT_DIST, mount_spa


def create_app(session_factory=None, web_dist: Path | None = None) -> FastAPI:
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

    for module in (
        system,
        ai,
        pf,
        pf_holdings,
        pf_rebalance,
        pf_statistics,
        pf_views,
        trades,
        fx_rate,
        instruments,
        marks,
        markets,
        calendar,
        rates,
        econ,
        pred,
        vols,
        jobs,
        geo,
        wl,
        options,
        opay,
        surface,
        sec,
        forex,
        alerts,
        news,
        market_data,
        val,
        val_export,
        val_scenarios,
        val_statements,
        comps,
    ):
        app.include_router(module.router)
    mount_mcp(app)  # /mcp, guarded by the write_guard middleware (#153)
    # The React build is served last, so API routes always match first (#135).
    mount_spa(app, web_dist or DEFAULT_DIST)
    return app


app = create_app()
