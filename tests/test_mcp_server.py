"""MCP server (#153): read tools only, provenance on results, same auth as writes."""

from __future__ import annotations

import asyncio
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import auth
from app.api.main import create_app
from app.api.mcp.server import build_server, scrub

READ_TOOLS = {
    "portfolio_summary",
    "holdings",
    "trades",
    "watchlist",
    "valuation",
    "belief",
    "signals",
    "options_summary",
    "filings",
    "filing_diffs",
    "rates",
    "econ_series",
    "pred_markets",
    "jobs_status",
    "fx_research",
    "geo_context",
}


PROPOSAL_TOOLS = {
    "draft_narrative",
    "propose_trade",
    "propose_order_levels",
    "propose_watchlist_change",
}


def _stub_app() -> FastAPI:
    stub = FastAPI()

    @stub.get("/api/wl")
    def wl() -> dict:
        return {"rows": [{"ticker": "AAA"}], "api_token": "hunter2"}

    @stub.post("/api/wl")
    def wl_post() -> dict:  # must never be reachable from a tool
        raise AssertionError("tools must not write")

    return stub


def test_exactly_the_read_and_proposal_tools():
    names = {t.name for t in asyncio.run(build_server(_stub_app()).list_tools())}
    assert names == READ_TOOLS | PROPOSAL_TOOLS


def _call(server, name, args):
    res = asyncio.run(server.call_tool(name, args))
    body = getattr(res, "structuredContent", None)
    if not body:
        body = json.loads(res.content[0].text)
    return body.get("result", body) if set(body) == {"result"} else body


def test_result_has_provenance_and_no_secrets():
    result = _call(build_server(_stub_app()), "watchlist", {})
    assert result["status"] == "ok"
    assert result["source"] == "platform API GET /api/wl"
    assert result["retrieved_at"]
    assert result["data"] == {"rows": [{"ticker": "AAA"}]}


def test_geo_context_unavailable():
    result = _call(build_server(_stub_app()), "geo_context", {"ticker": "AAA"})
    assert result["status"] == "unavailable"


def test_filing_diffs_tool():
    stub = _stub_app()

    @stub.get("/api/instruments/resolve")
    def resolve(q: str) -> dict:
        if q == "AAA":
            return {"status": "ok", "matches": [{"id": 7}]}
        return {"status": "ok", "matches": []}

    @stub.get("/api/fa/7/filing-diffs")
    def diffs() -> dict:
        return {"status": "ok", "rows": [{"section": "risk_factors", "added_count": 2}]}

    srv = build_server(stub)
    ok = _call(srv, "filing_diffs", {"ticker": "AAA"})
    assert ok["status"] == "ok"
    assert ok["source"] == "platform API GET /api/fa/7/filing-diffs"
    assert ok["data"]["rows"][0]["added_count"] == 2
    miss = _call(srv, "filing_diffs", {"ticker": "NONE"})
    assert miss["status"] == "unavailable"


def test_scrub_drops_secret_keys():
    assert scrub({"a": 1, "Token": "x", "n": [{"password": "p", "b": 2}]}) == {
        "a": 1,
        "n": [{"b": 2}],
    }


def test_mcp_path_needs_auth_for_every_method(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", "tok")
    assert not auth.check("GET", "/mcp/", "8.8.8.8", {})[0]
    assert not auth.check("POST", "/mcp", "8.8.8.8", {})[0]
    assert auth.check("POST", "/mcp/", "8.8.8.8", {"x-terminal-token": "tok"})[0]
    assert auth.check("POST", "/mcp/", "192.168.1.5", {})[0]
    assert not auth.check("POST", "/mcp/", "127.0.0.1", {"cf-ray": "1"})[0]
    assert auth.check("GET", "/api/health", "8.8.8.8", {})[0]


def test_mcp_endpoint_is_guarded_on_the_real_app(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", "tok")
    client = TestClient(create_app(session_factory=None))
    r = client.post("/mcp/", json={}, headers={"cf-ray": "1"})
    assert r.status_code == 401
