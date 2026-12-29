"""Read-only MCP tools over the platform API (#153; docs/spec/07-ai-framework.md).

Every tool is a GET against the API app, called in-process, so the tools reuse the
routers' validation and can never write. Each result is wrapped with its source
(the API path) and the retrieval time; the API's own as-of and provenance fields
stay inside ``data``. Keys that look like secrets are dropped.
"""

from __future__ import annotations

import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

_SECRET_KEY = re.compile(r"token|secret|password|api[_-]?key|authorization", re.I)


def scrub(value: Any) -> Any:
    """Drop secret-looking keys, recursively."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if not _SECRET_KEY.search(str(k))}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def envelope(path: str, data: Any, status: str = "ok", reason: str | None = None):
    out = {
        "status": status,
        "source": f"platform API GET {path}",
        "retrieved_at": datetime.now(UTC).isoformat(),
        "data": scrub(data),
    }
    if reason:
        out["reason"] = reason
    return out


def unavailable(path: str, reason: str) -> dict:
    return envelope(path, None, status="unavailable", reason=reason)


class Fetcher:
    """GET-only client bound to an ASGI app."""

    def __init__(self, asgi_app) -> None:
        self._app = asgi_app

    async def get(self, path: str, params: dict | None = None) -> dict:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        transport = httpx.ASGITransport(app=self._app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as c:
            r = await c.get(path, params=params)
        try:
            body = r.json()
        except ValueError:
            return unavailable(path, f"non-JSON response (HTTP {r.status_code})")
        if r.status_code >= 400:
            return envelope(path, body, status="error", reason=f"HTTP {r.status_code}")
        return envelope(path, body)

    async def instrument_id(self, ticker: str) -> int | None:
        r = await self.get("/api/instruments/resolve", {"q": ticker})
        matches = (r.get("data") or {}).get("matches") or []
        if not matches:
            return None
        m = matches[0]
        return m.get("id", m.get("instrument_id"))


def build_server(asgi_app=None) -> MCPServer:
    """Build the MCP server. ``asgi_app`` defaults to the platform API app."""
    if asgi_app is None:
        from app.api.main import app as asgi_app

    f = Fetcher(asgi_app)
    mcp = MCPServer(name="platform")

    async def by_ticker(ticker: str, suffix: str) -> dict:
        iid = await f.instrument_id(ticker)
        if iid is None:
            return unavailable(f"/api/val/?/{suffix}", f"no instrument for {ticker}")
        return await f.get(f"/api/val/{iid}/{suffix}")

    @mcp.tool()
    async def portfolio_summary() -> dict:
        """NAV, cash by currency, P&L and exposure."""
        return await f.get("/api/pf/summary")

    @mcp.tool()
    async def holdings() -> dict:
        """Positions with marks, mark method, P&L, FV gap, TP/SL and warnings."""
        return await f.get("/api/pf/holdings")

    @mcp.tool()
    async def trades(
        account: str = "MAIN",
        start: str | None = None,
        end: str | None = None,
        limit: int = 200,
    ) -> dict:
        """Trades in an optional ISO date range (start, end inclusive)."""
        r = await f.get("/api/trades", {"account": account, "limit": limit})
        data = r.get("data")
        rows = data.get("rows") if isinstance(data, dict) else None
        if rows and (start or end):
            data["rows"] = [
                t
                for t in rows
                if (not start or str(t.get("trade_date", "")) >= start)
                and (not end or str(t.get("trade_date", "")) <= end)
            ]
        return r

    @mcp.tool()
    async def watchlist() -> dict:
        """Watchlist entries."""
        return await f.get("/api/wl")

    @mcp.tool()
    async def valuation(ticker: str) -> dict:
        """Latest valuation run: per-share value, inputs with provenance, audit."""
        return await by_ticker(ticker, "latest")

    @mcp.tool()
    async def belief(ticker: str) -> dict:
        """Belief band and coverage note."""
        return await by_ticker(ticker, "belief")

    @mcp.tool()
    async def signals(ticker: str) -> dict:
        """Latest signal families and verdict."""
        return await by_ticker(ticker, "signals")

    @mcp.tool()
    async def options_summary(universe: str = "all", limit: int = 50) -> dict:
        """IV rank and rich/cheap screen; universe is all, holdings or watchlist."""
        return await f.get(
            "/api/surface/richcheap", {"universe": universe, "limit": limit}
        )

    @mcp.tool()
    async def filings(ticker: str) -> dict:
        """Selected filing facts (statements) with sources."""
        iid = await f.instrument_id(ticker)
        if iid is None:
            return unavailable("/api/fa/?/statements", f"no instrument for {ticker}")
        return await f.get(f"/api/fa/{iid}/statements")

    @mcp.tool()
    async def filing_diffs(ticker: str) -> dict:
        """Paragraph-level changes in Item 1A and MD&A versus the prior filing."""
        iid = await f.instrument_id(ticker)
        if iid is None:
            return unavailable("/api/fa/?/filing-diffs", f"no instrument for {ticker}")
        return await f.get(f"/api/fa/{iid}/filing-diffs")

    @mcp.tool()
    async def rates(curve: str | None = None, date: str = "latest") -> dict:
        """Curve points and key rates, plus FOMC probabilities."""
        return {
            "curve": await f.get("/api/rates/curve", {"curve": curve, "date": date}),
            "key_rates": await f.get("/api/rates/key"),
            "fomc": await f.get("/api/pred/fomc"),
        }

    @mcp.tool()
    async def econ_series(series_id: str, limit: int = 500) -> dict:
        """Observations for a series id."""
        return await f.get(
            f"/api/econ/series/{series_id}/observations", {"limit": limit}
        )

    @mcp.tool()
    async def pred_markets(linked_code: str | None = None) -> dict:
        """Prediction-market prices, optionally filtered by linked code."""
        return await f.get("/api/pred/markets", {"linked_code": linked_code})

    @mcp.tool()
    async def jobs_status() -> dict:
        """Job runs and data-quality flags."""
        return {
            "jobs": await f.get("/api/jobs"),
            "data_quality": await f.get("/api/jobs/dq"),
        }

    @mcp.tool()
    async def fx_research() -> dict:
        """Forex research ledger records (read only)."""
        return await f.get("/api/fx/ledger")

    @mcp.tool()
    async def geo_context(ticker: str) -> dict:
        """GIS context. Unavailable until the GIS research issue approves the link."""
        return unavailable("/api/geo", "GIS link not approved yet; GIS unavailable")

    from app.api.mcp.proposals import register_proposal_tools

    register_proposal_tools(mcp, f, asgi_app)

    return mcp


def mount_mcp(app) -> None:
    """Serve the MCP streamable HTTP endpoint at /mcp on the API app.

    Call before the SPA mount so /mcp matches first. The session manager is
    started from the app's lifespan.
    """
    server = build_server(app)
    app.mount(
        "/mcp",
        server.streamable_http_app(
            streamable_http_path="/",
            # app.api.auth.check guards /mcp; the SDK's Host-header allow-list
            # would reject LAN and Tailscale host names.
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=False
            ),
        ),
    )
    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        async with server.session_manager.run():
            async with inner(a):
                yield

    app.router.lifespan_context = lifespan
