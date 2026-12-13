"""Unit tests for MCP proposal tools (#154; docs/spec/07-ai-framework.md).

Proves all four proposal tools write strictly to ``ai.drafts`` with
``status="draft"``, validate inputs with the API's Pydantic models,
return provenance envelopes, and never modify ``pf`` / ``order`` / ``watchlist`` rows.
"""

from __future__ import annotations

import asyncio
import copy
import json
from dataclasses import dataclass, field

from fastapi import FastAPI

from app.api.db.models_ops import Draft
from app.api.mcp.server import build_server


@dataclass
class _Store:
    drafts: list[Draft] = field(default_factory=list)
    pf_trades: list[dict] = field(
        default_factory=lambda: [{"id": 1, "instrument_id": 10, "side": "buy"}]
    )
    pf_orders: list[dict] = field(
        default_factory=lambda: [
            {"id": 7, "take_profit": "150.00", "stop_loss": "95.00", "status": "active"}
        ]
    )
    pf_watchlist: list[dict] = field(
        default_factory=lambda: [{"instrument_id": 10, "note": "core"}]
    )

    def snapshot_pf(self) -> tuple[list[dict], list[dict], list[dict]]:
        return (
            copy.deepcopy(self.pf_trades),
            copy.deepcopy(self.pf_orders),
            copy.deepcopy(self.pf_watchlist),
        )


class _FakeSession:
    def __init__(self, store: _Store) -> None:
        self._store = store
        self._pending: list[Draft] = []

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *args) -> None:
        return None

    def add(self, obj: object) -> None:
        if not isinstance(obj, Draft):
            raise AssertionError(f"expected Draft, got {type(obj)}")
        self._pending.append(obj)

    def commit(self) -> None:
        for obj in self._pending:
            obj.id = len(self._store.drafts) + 1
            self._store.drafts.append(obj)
        self._pending.clear()

    def refresh(self, obj: object) -> None:
        return None


def _stub_app(store: _Store) -> FastAPI:
    app = FastAPI()
    app.state.session_factory = lambda: _FakeSession(store)

    @app.get("/api/instruments/resolve")
    def resolve(q: str = "") -> dict:
        if q.upper() == "AAPL":
            return {"matches": [{"id": 10, "display_symbol": "AAPL"}]}
        return {"matches": []}

    @app.post("/api/trades")
    @app.post("/api/wl")
    @app.post("/api/ai/drafts/{draft_id}/approve")
    def forbidden_write() -> dict:
        raise AssertionError("proposal tools must never call write or approve routes")

    return app


def _call(server, name: str, args: dict) -> dict:
    res = asyncio.run(server.call_tool(name, args))
    body = getattr(res, "structuredContent", None)
    if not body:
        body = json.loads(res.content[0].text)
    return body.get("result", body) if set(body) == {"result"} else body


def test_draft_narrative_writes_draft_only() -> None:
    store = _Store()
    before = store.snapshot_pf()
    srv = build_server(_stub_app(store))

    out = _call(
        srv,
        "draft_narrative",
        {
            "subject": "AAPL",
            "body": "Fair value is $210.00.",
            "tool_refs": [
                {
                    "tool": "valuation",
                    "result": {"value": "210.00"},
                    "api_token": "secret",
                }
            ],
        },
    )

    assert out["status"] == "ok"
    assert out["source"] == "ai.drafts"
    assert out["retrieved_at"]
    assert out["data"] == {
        "draft_id": 1,
        "kind": "narrative",
        "subject": "AAPL",
        "status": "draft",
    }
    assert len(store.drafts) == 1
    d = store.drafts[0]
    assert d.kind == "narrative"
    assert d.status == "draft"
    assert d.proposal is None
    assert d.tool_calls == [{"tool": "valuation", "result": {"value": "210.00"}}]
    assert store.snapshot_pf() == before


def test_propose_trade_writes_draft_only_and_leaves_pf_unchanged() -> None:
    store = _Store()
    before = store.snapshot_pf()
    srv = build_server(_stub_app(store))

    out = _call(
        srv,
        "propose_trade",
        {
            "instrument": "AAPL",
            "side": "buy",
            "qty": "5",
            "price": "195.50",
            "rationale": "Discount to fair value.",
            "tool_refs": [{"tool": "valuation"}],
        },
    )

    assert out["status"] == "ok"
    assert out["source"] == "ai.drafts"
    assert out["data"]["kind"] == "trade_proposal"
    assert out["data"]["status"] == "draft"
    assert len(store.drafts) == 1
    d = store.drafts[0]
    assert d.proposal["trade"]["instrument_id"] == 10
    assert d.proposal["trade"]["side"] == "buy"
    assert d.proposal["trade"]["quantity"] == "5"
    assert d.proposal["trade"]["price"] == "195.50"
    assert d.proposal["rationale"] == "Discount to fair value."
    assert store.snapshot_pf() == before


def test_propose_order_levels_writes_draft_only_and_leaves_orders_unchanged() -> None:
    store = _Store()
    before = store.snapshot_pf()
    srv = build_server(_stub_app(store))

    out = _call(
        srv,
        "propose_order_levels",
        {
            "position": 7,
            "tp": "165.00",
            "rationale": "Raise TP to updated fair value.",
        },
    )

    assert out["status"] == "ok"
    assert out["source"] == "ai.drafts"
    assert out["data"] == {
        "draft_id": 1,
        "kind": "order_level_change",
        "subject": "order:7",
        "status": "draft",
    }
    assert len(store.drafts) == 1
    d = store.drafts[0]
    assert d.proposal == {
        "order_id": 7,
        "take_profit": "165.00",
        "rationale": "Raise TP to updated fair value.",
    }
    assert store.snapshot_pf() == before


def test_propose_watchlist_change_writes_draft_only() -> None:
    store = _Store()
    before = store.snapshot_pf()
    srv = build_server(_stub_app(store))

    out = _call(
        srv,
        "propose_watchlist_change",
        {
            "action": "remove",
            "instrument": "AAPL",
            "rationale": "Already held in MAIN.",
            "note": "trim",
            "tags": ["tech"],
        },
    )

    assert out["status"] == "ok"
    assert out["source"] == "ai.drafts"
    assert out["data"]["kind"] == "watchlist_change"
    assert out["data"]["status"] == "draft"
    assert len(store.drafts) == 1
    d = store.drafts[0]
    assert d.proposal == {
        "instrument_id": 10,
        "action": "remove",
        "note": "trim",
        "tags": ["tech"],
        "rationale": "Already held in MAIN.",
    }
    assert store.snapshot_pf() == before


def test_invalid_inputs_return_error_without_writing_drafts_or_pf() -> None:
    store = _Store()
    before = store.snapshot_pf()
    srv = build_server(_stub_app(store))

    bad_trade = _call(
        srv,
        "propose_trade",
        {"instrument": "AAPL", "side": "buy", "qty": "not-a-number", "rationale": "x"},
    )
    assert bad_trade["status"] == "error"

    unknown_ticker = _call(
        srv,
        "propose_watchlist_change",
        {"action": "add", "instrument": "NOPE", "rationale": "watch"},
    )
    assert unknown_ticker["status"] == "unavailable"

    empty_levels = _call(
        srv,
        "propose_order_levels",
        {"position": 7, "rationale": "missing levels"},
    )
    assert empty_levels["status"] == "error"

    non_positive_sl = _call(
        srv,
        "propose_order_levels",
        {"position": 7, "sl": "-5", "rationale": "bad sl"},
    )
    assert non_positive_sl["status"] == "error"

    assert store.drafts == []
    assert store.snapshot_pf() == before
