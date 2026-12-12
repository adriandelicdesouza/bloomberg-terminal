"""AI drafts routes (#156): list, detail, approve (idempotent, token), reject.

The post-check unit tests need no database. The route tests need
PF_TEST_DATABASE_URL (a disposable Postgres 17; the module resets the schema).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api.main import create_app
from app.api.routers.ai import unmatched_figures
from tests.api.conftest import DB_URL, add_stock, reset_and_migrate

LAN = ("192.168.2.40", 50000)
OUTSIDE = ("8.8.8.8", 50000)
TOKEN = "test-token-0123456789"
AUTH = {"x-terminal-token": TOKEN}


# ---------------------------------------------------------------- post-check
def test_figures_with_a_matching_tool_result_pass() -> None:
    calls = [{"tool": "val_latest", "result": {"value": "412.50", "upside": 12.4}}]
    assert unmatched_figures("Fair value is $412.50, upside 12.4%.", calls) == []


def test_figures_without_a_match_are_reported() -> None:
    calls = [{"tool": "val_latest", "result": {"value": "412.50"}}]
    bad = unmatched_figures("Fair value is $412.50 and margin 31.7%.", calls)
    assert bad == ["31.7%"]


def test_a_rounded_figure_matches_its_source() -> None:
    calls = [{"tool": "t", "result": {"x": "412.5071"}}]
    assert unmatched_figures("About 412.51 per share.", calls) == []
    assert unmatched_figures("About 412.52 per share.", calls) == ["412.52"]


def test_years_and_bare_counts_are_not_figures() -> None:
    assert unmatched_figures("In 2026, 3 filings arrived.", []) == []


# ------------------------------------------------------------------- routes
pytestmark_db = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")


@pytest.fixture(scope="module")
def factory():
    if not DB_URL:
        pytest.skip("needs PF_TEST_DATABASE_URL")
    reset_and_migrate(DB_URL)
    eng = create_engine(DB_URL)
    f = sessionmaker(bind=eng, expire_on_commit=False)
    yield f
    eng.dispose()
    reset_and_migrate(DB_URL)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", TOKEN)
    monkeypatch.delenv("TERMINAL_TRUST_CF_ACCESS", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_LAN", raising=False)
    monkeypatch.delenv("AI_RUNNER_ENABLED", raising=False)


def _client(factory, addr=LAN) -> TestClient:
    return TestClient(create_app(session_factory=factory), client=addr)


def _seed(factory, kind, subject, body="", proposal=None, calls=None, status="draft"):
    from app.api.db.models_ops import Draft

    with factory() as s:
        d = Draft(
            kind=kind,
            subject=subject,
            body=body,
            proposal=proposal,
            model="claude-haiku-5-5",
            provider="claude_cli",
            tool_calls=calls or [],
            status=status,
        )
        s.add(d)
        s.commit()
        return d.id


def _watch_proposal(factory, symbol):
    with factory() as s:
        inst = add_stock(s, symbol)
        s.commit()
        return inst.id


@pytestmark_db
def test_list_defaults_newest_first_with_runner_flag(factory) -> None:
    a = _seed(factory, "narrative", "AAPL", "Value 10.00", calls=[{"result": 10.0}])
    b = _seed(factory, "narrative", "MSFT", "Margin 99.9%")
    body = _client(factory).get("/api/ai/drafts").json()
    ids = [r["id"] for r in body["rows"]]
    assert ids.index(b) < ids.index(a)
    assert body["runner_enabled"] is False
    checks = {r["id"]: r["post_check"] for r in body["rows"]}
    assert checks[a] == "ok" and checks[b] == "unmatched figures"


@pytestmark_db
def test_list_filters_by_status_and_kind(factory) -> None:
    r = _seed(factory, "watchlist_change", "NVDA", status="rejected")
    rows = _client(factory).get("/api/ai/drafts", params={"status": "rejected"}).json()
    assert r in [x["id"] for x in rows["rows"]]
    assert all(x["status"] == "rejected" for x in rows["rows"])
    kinds = _client(factory).get("/api/ai/drafts", params={"kind": "bogus"})
    assert kinds.status_code == 422


@pytestmark_db
def test_detail_of_a_narrative_lists_unmatched_figures(factory) -> None:
    d = _seed(factory, "narrative", "AAPL", "Margin 31.7% today", calls=[])
    out = _client(factory).get(f"/api/ai/drafts/{d}").json()
    assert out["body"] == "Margin 31.7% today"
    assert out["unmatched"] == ["31.7%"]
    assert out["status"] == "draft"
    assert _client(factory).get("/api/ai/drafts/99999999").status_code == 404


@pytestmark_db
def test_approve_needs_the_token_off_the_lan(factory) -> None:
    d = _seed(factory, "narrative", "AAPL", "x")
    c = _client(factory, OUTSIDE)
    assert c.post(f"/api/ai/drafts/{d}/approve").status_code == 401
    assert c.post(f"/api/ai/drafts/{d}/reject").status_code == 401
    assert c.post(f"/api/ai/drafts/{d}/approve", headers=AUTH).status_code == 200


@pytestmark_db
def test_approve_is_idempotent_and_writes_once(factory) -> None:
    from sqlalchemy import func, select

    from app.api.db.models_pf import WatchlistItem

    iid = _watch_proposal(factory, "IDEM")
    d = _seed(
        factory,
        "watchlist_change",
        "IDEM",
        proposal={"instrument_id": iid, "action": "add", "note": "from draft"},
    )
    c = _client(factory)
    first = c.post(f"/api/ai/drafts/{d}/approve", headers=AUTH, json={})
    second = c.post(f"/api/ai/drafts/{d}/approve", headers=AUTH, json={})
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["applied_rows"] == [{"table": "pf.watchlist", "id": iid}]
    with factory() as s:
        n = s.scalar(
            select(func.count())
            .select_from(WatchlistItem)
            .where(WatchlistItem.instrument_id == iid)
        )
        logged = s.execute(
            text("SELECT count(*) FROM pf.integrity_log WHERE reason = :r"),
            {"r": f"draft:{d}"},
        ).scalar()
    assert n == 1 and logged == 1
    assert c.get(f"/api/ai/drafts/{d}").json()["status"] == "applied"


@pytestmark_db
def test_approve_with_edits_applies_the_edited_values(factory) -> None:
    from app.api.db.models_pf import WatchlistItem

    iid = _watch_proposal(factory, "EDITD")
    d = _seed(
        factory,
        "watchlist_change",
        "EDITD",
        proposal={"instrument_id": iid, "action": "add", "note": "old"},
    )
    r = _client(factory).post(
        f"/api/ai/drafts/{d}/approve", headers=AUTH, json={"edits": {"note": "new"}}
    )
    assert r.status_code == 200
    with factory() as s:
        assert s.get(WatchlistItem, iid).note == "new"


@pytestmark_db
def test_a_failed_write_leaves_the_draft_pending(factory) -> None:
    d = _seed(
        factory,
        "watchlist_change",
        "NOPE",
        proposal={"instrument_id": 987654321, "action": "add"},
    )
    c = _client(factory)
    assert c.post(f"/api/ai/drafts/{d}/approve", headers=AUTH).status_code == 404
    assert c.get(f"/api/ai/drafts/{d}").json()["status"] == "draft"


@pytestmark_db
def test_reject_keeps_the_draft_and_blocks_a_later_approve(factory) -> None:
    d = _seed(factory, "narrative", "AAPL", "x")
    c = _client(factory)
    r = c.post(f"/api/ai/drafts/{d}/reject", headers=AUTH)
    assert r.status_code == 200 and r.json()["draft_status"] == "rejected"
    assert c.get(f"/api/ai/drafts/{d}").json()["status"] == "rejected"
    assert c.post(f"/api/ai/drafts/{d}/approve", headers=AUTH).status_code == 409


@pytestmark_db
def test_an_applied_draft_cannot_be_rejected(factory) -> None:
    d = _seed(factory, "narrative", "AAPL", "x")
    c = _client(factory)
    assert c.post(f"/api/ai/drafts/{d}/approve", headers=AUTH).status_code == 200
    assert c.post(f"/api/ai/drafts/{d}/reject", headers=AUTH).status_code == 409


@pytestmark_db
def test_val_narrative_lookup_stays_unavailable_while_the_runner_is_off(
    factory,
) -> None:
    body = (
        _client(factory)
        .get(
            "/api/ai/drafts", params={"subject": "1", "kind": "narrative", "latest": 1}
        )
        .json()
    )
    assert body["status"] == "unavailable"
    assert "AI_RUNNER_ENABLED=0" in body["reason"]
