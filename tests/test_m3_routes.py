"""API routes for #184 (GIS proxy) and the M3 pages: geo, econ, rates, pred, surface,
jobs.

GIS tests never touch the network: a fake GeoClient, or a GeoClient whose httpx
transport is a mock that records calls. DB route tests run only when
PF_TEST_DATABASE_URL names a disposable Postgres 17 database (they drop and
recreate its schemas).
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from platform_geo import GeoClient, GeoSettings, GeoUnavailable

from app.api.main import create_app

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _clean_database(monkeypatch):
    """Start every test from a migrated, empty database (see tests/db_reset.py)."""
    if not DB_URL:
        return
    from tests.db_reset import reset_database

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)


ROOT = Path(__file__).resolve().parents[1]
LAN = ("192.168.2.40", 50000)

needs_db = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)


@pytest.fixture(autouse=True)
def _no_token(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", "test-token-0123456789")
    monkeypatch.delenv("TERMINAL_TRUST_CF_ACCESS", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_LAN", raising=False)
    for name in (
        "NOTIFY_OUTBOUND_ENABLED",
        "AI_RUNNER_ENABLED",
        "AI_API_ADAPTER_ENABLED",
        "BOND_CREDIT_SPREAD_ENABLED",
        "GEO_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)


# ----------------------------------------------------------------- GIS proxy


class FakeGeo:
    """Stands in for packages/geo.GeoClient. Each method returns canned data or a
    failure."""

    def __init__(self, answer=None):
        self.answer = answer
        self.calls: list[tuple[str, tuple, dict]] = []

    def _do(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if isinstance(self.answer, GeoUnavailable):
            return self.answer
        if callable(self.answer):
            return self.answer(name)
        return self.answer

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: self._do(name, *a, **k)


def _geo_client(fake) -> TestClient:
    app = create_app(session_factory=None)
    app.state.geo_client = fake
    return TestClient(app, client=LAN)


def test_geo_layers_passes_client_payload_unchanged():
    payload = {
        "rows": [{"id": "ind-x", "label": "X", "legend": [], "default_visible": True}]
    }
    client = _geo_client(FakeGeo(payload))
    r = client.get("/api/geo/layers")
    assert r.status_code == 200
    assert r.json() == payload


def test_geo_failure_is_503_with_reason():
    client = _geo_client(FakeGeo(GeoUnavailable("layers", "unreachable")))
    r = client.get("/api/geo/layers")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "unavailable"
    assert body["reason"] == "GIS unavailable: unreachable"
    assert body["route"] == "layers" and body["kind"] == "unreachable"


def test_geo_empty_layer_list_is_still_ok():
    client = _geo_client(FakeGeo({"rows": []}))
    assert client.get("/api/geo/layers").json() == {"rows": []}


def test_geo_tile_bytes_and_empty_tile():
    client = _geo_client(FakeGeo(lambda name: b"\x1a\x02mvt"))
    r = client.get("/api/geo/tiles/county/4/3/5.mvt?indicator=ind-x")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.mapbox-vector-tile")
    assert r.content == b"\x1a\x02mvt"
    empty = _geo_client(FakeGeo(b"")).get("/api/geo/tiles/county/4/3/5.mvt")
    assert empty.status_code == 204


def test_geo_tile_failure_is_503():
    client = _geo_client(FakeGeo(GeoUnavailable("tile", "timeout")))
    r = client.get("/api/geo/tiles/county/4/3/5.mvt")
    assert r.status_code == 503 and r.json()["kind"] == "timeout"


def test_geo_routes_pass_arguments_to_client():
    fake = FakeGeo({"ok": True})
    client = _geo_client(fake)
    client.get("/api/geo/breaks/county/ind-x?period=2024-01-01")
    client.get("/api/geo/news/county/06037?topic=housing&limit=5")
    client.get("/api/geo/search?text=los")
    names = [c[0] for c in fake.calls]
    assert names == ["breaks", "news", "search"]
    assert fake.calls[0][2] == {"period": dt.date(2024, 1, 1)}
    assert fake.calls[1][2] == {"topic": "housing", "limit": 5}


def test_geo_live_events_rejects_bad_bbox_before_calling_gis():
    fake = FakeGeo({"type": "FeatureCollection"})
    client = _geo_client(fake)
    assert client.get("/api/geo/live-events?bbox=1,2,3").status_code == 422
    assert fake.calls == []


def test_geo_unconfigured_returns_503_without_network():
    app = create_app(session_factory=None)
    app.state.geo_client = GeoClient(GeoSettings(base_url=None))
    client = TestClient(app, client=LAN)
    r = client.get("/api/geo/layers")
    assert r.status_code == 503 and r.json()["kind"] == "not_configured"


def test_geo_missing_config_reports_not_configured_from_env():
    # No injected client: the router builds one from GEO_* env. With GEO_BASE_URL unset
    # (the fixture clears it) the page must get not_configured, not a network error.
    app = create_app(session_factory=None)
    client = TestClient(app, client=LAN)
    r = client.get("/api/geo/layers")
    body = r.json()
    assert r.status_code == 503
    assert body["kind"] == "not_configured"
    assert body["reason"] == "GIS unavailable: not_configured"


def test_geo_client_path_uses_packages_geo_only_with_mock_transport():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"rows": []})

    geo = GeoClient(
        GeoSettings(base_url="http://gis.invalid"),
        transport=httpx.MockTransport(handler),
    )
    app = create_app(session_factory=None)
    app.state.geo_client = geo
    r = TestClient(app, client=LAN).get("/api/geo/layers")
    assert r.status_code == 200 and seen == ["/api/layers"]


# ------------------------------------------------------------- DB route tests


def _reset_and_migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    eng = create_engine(url)
    with eng.begin() as conn:
        names = (
            conn.execute(
                text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(str(ROOT / "app" / "migrations" / "alembic.ini")), "head")


@pytest.fixture(scope="module")
def factory():
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    _reset_and_migrate(DB_URL)
    eng = create_engine(DB_URL)
    yield sessionmaker(bind=eng, expire_on_commit=False)
    eng.dispose()


@pytest.fixture
def db(factory):
    """Each test starts with the seed data this module needs (idempotent per module)."""
    from sqlalchemy import text

    with factory() as s:
        s.execute(text("TRUNCATE econ.observations, econ.series CASCADE"))
        s.execute(text("TRUNCATE market.yield_curves, econ.fomc_probabilities CASCADE"))
        s.commit()
    return factory


def _client(factory) -> TestClient:
    return TestClient(create_app(session_factory=factory), client=LAN)


NOW = dt.datetime(2026, 12, 4, 15, 0, tzinfo=dt.UTC)


def _seed_econ(factory) -> None:
    from app.api.db.models_econ import Observation, Series

    with factory() as s:
        s.add(
            Series(
                id="FRED:DGS10",
                title="10Y Treasury",
                frequency="D",
                units="Percent",
                seasonal_adjustment="NSA",
                notes="test",
                source="test",
                retrieved_at=NOW,
            )
        )
        s.add(
            Series(
                id="FRED:EMPTY",
                title="Empty",
                frequency="M",
                units="Index",
                source="test",
                retrieved_at=NOW,
            )
        )
        s.flush()
        s.add_all(
            [
                Observation(
                    series_id="FRED:DGS10",
                    obs_date=dt.date(2026, 12, 3),
                    value=Decimal("4.05"),
                    vintage=dt.date(2026, 12, 3),
                    source="test",
                    retrieved_at=NOW,
                ),
                Observation(
                    series_id="FRED:DGS10",
                    obs_date=dt.date(2026, 12, 4),
                    value=Decimal("4.10"),
                    vintage=dt.date(2026, 12, 4),
                    source="test",
                    retrieved_at=NOW,
                ),
            ]
        )
        s.commit()


def _seed_curves(factory) -> None:
    from app.api.db.models_market import YieldCurve

    rows = []
    for day, base in (
        (dt.date(2026, 12, 4), Decimal("4.00")),
        (dt.date(2026, 12, 3), Decimal("3.90")),
        (dt.date(2025, 12, 4), Decimal("3.50")),
    ):
        for months, add in ((24, Decimal("0.10")), (120, Decimal("0.30"))):
            rows.append(
                YieldCurve(
                    curve_id="UST_PAR",
                    curve_date=day,
                    tenor_months=months,
                    rate=base + add,
                    vintage=day,
                    source="treasury-test",
                    retrieved_at=NOW,
                )
            )
    with factory() as s:
        s.add_all(rows)
        s.commit()


@needs_db
def test_econ_dashboards_list_six_tabs_and_unavailable_without_data(db):
    client = _client(db)
    body = client.get("/api/econ/dashboards").json()
    assert body["status"] == "ok" and len(body["groups"]) == 6
    group = client.get("/api/econ/dashboards/inflation").json()
    assert group["status"] == "unavailable" and group["rows"] == []
    assert client.get("/api/econ/dashboards/nope").status_code == 404


@needs_db
def test_econ_dashboard_rows_use_stored_values_only(db):
    _seed_econ(db)
    client = _client(db)
    group = client.get("/api/econ/dashboards/markets").json()
    assert group["status"] == "ok"
    row = next(r for r in group["rows"] if r["series_id"] == "FRED:DGS10")
    # NUMERIC keeps the column scale, so compare the value, not its text.
    assert row["last"]["status"] == "ok"
    assert Decimal(row["last"]["value"]) == Decimal("4.10")
    assert row["last"]["source"] == "test"
    assert row["last"]["as_of"] == NOW.isoformat()
    assert Decimal(row["prev"]["value"]) == Decimal("4.05")
    assert Decimal(row["chg"]["value"]) == Decimal("0.05")
    assert row["period"] == "2026-12-04"
    # A series with no observations stays unavailable, never zero.
    missing = [r for r in group["rows"] if r["series_id"] != "FRED:DGS10"]
    assert all(r["last"]["status"] == "unavailable" for r in missing)


@needs_db
def test_econ_series_info_ok_unknown_and_empty_vintages(db):
    _seed_econ(db)
    client = _client(db)
    info = client.get("/api/econ/series/FRED:DGS10").json()
    assert info["series_id"] == "FRED:DGS10" and info["units"] == "Percent"
    assert info["format"] is None and info["chart_hint"] is None
    assert client.get("/api/econ/series/NOPE").status_code == 404
    vints = client.get("/api/econ/series/FRED:DGS10/vintages").json()
    assert vints["status"] == "ok" and vints["vintages"] == ["2026-12-03", "2026-12-04"]
    empty = client.get("/api/econ/series/FRED:EMPTY/vintages").json()
    assert empty["status"] == "unavailable" and empty["vintages"] == []


@needs_db
def test_rates_curve_ok_compare_and_unavailable(db):
    _seed_curves(db)
    client = _client(db)
    body = client.get("/api/rates/curve?curve=ust_par&date=latest&compare=1W,1Y").json()
    assert body["status"] == "ok" and body["curve_date"] == "2026-12-04"
    ten = next(r for r in body["rows"] if r["tenor"]["value"] == "10Y")
    assert Decimal(ten["yield"]["value"]) == Decimal("4.30")
    # No curve on or before 2026-11-27, so the 1W comparison is the 2025-12-04 curve
    # (3.80).
    assert Decimal(ten["chg_1w_bp"]["value"]) == Decimal("50")
    assert Decimal(ten["chg_1y_bp"]["value"]) == Decimal("50")
    assert {c["name"] for c in body["curves"]} == {"today", "1W", "1Y"}
    bad = client.get("/api/rates/curve?curve=nope").json()
    assert bad["status"] == "unavailable" and bad["rows"] == []


@needs_db
def test_rates_curve_missing_comparison_is_per_value_unavailable(db):
    _seed_curves(db)
    client = _client(db)
    body = client.get(
        "/api/rates/curve?curve=ust_par&date=2026-12-04&compare=1W"
    ).json()
    assert body["status"] == "ok"
    assert all(r["chg_1y_bp"]["status"] == "unavailable" for r in body["rows"])


@needs_db
def test_rates_key_rates_ok_and_unavailable(db):
    _seed_curves(db)
    client = _client(db)
    body = client.get("/api/rates/key").json()
    assert body["status"] == "ok" and body["as_of"] == "2026-12-04"
    spread = next(r for r in body["rows"] if r["key"] == "2s10s")
    assert Decimal(spread["value"]["value"]) == Decimal("0.20")
    assert Decimal(spread["chg_bp"]["value"]) == Decimal(
        "0"
    )  # 0.20 on both 12-03 and 12-04
    empty = _client(db)
    with db() as s:
        from sqlalchemy import text

        s.execute(text("TRUNCATE market.yield_curves CASCADE"))
        s.commit()
    none = empty.get("/api/rates/key").json()
    assert none["status"] == "unavailable" and none["rows"] == []


@needs_db
def test_pred_fomc_ok_and_empty(db):
    from app.api.db.models_econ import FomcProbability

    with db() as s:
        s.add_all(
            [
                FomcProbability(
                    meeting_date=dt.date(2027, 1, 27),
                    ts=NOW,
                    p_cut=Decimal("0.20"),
                    p_hold=Decimal("0.70"),
                    p_hike=Decimal("0.10"),
                    source="kalshi",
                    retrieved_at=NOW,
                ),
                FomcProbability(
                    meeting_date=dt.date(2027, 1, 27),
                    ts=NOW,
                    p_cut=Decimal("0.30"),
                    p_hold=Decimal("0.60"),
                    p_hike=Decimal("0.10"),
                    source="polymarket",
                    retrieved_at=NOW,
                ),
            ]
        )
        s.commit()
    client = _client(db)
    body = client.get("/api/pred/fomc").json()
    row = body["rows"][0]
    assert row["meeting_date"] == "2027-01-27"
    assert Decimal(row["p_cut"]["value"]) == Decimal(
        "0.25"
    )  # unweighted mean of kalshi and polymarket
    assert Decimal(row["gap_pts"]["value"]) == Decimal("10") and row["flags"] == [
        "venue_gap"
    ]
    assert Decimal(row["venues"]["kalshi"]["p_cut"]) == Decimal("0.20")
    assert row["chg_bp"]["status"] == "unavailable"
    assert body["current_target"]["status"] == "unavailable"
    assert body["venues_status"]["atlfed"]["status"] == "unavailable"
    with db() as s:
        from sqlalchemy import text

        s.execute(text("TRUNCATE econ.fomc_probabilities CASCADE"))
        s.commit()
    empty = client.get("/api/pred/fomc").json()
    assert empty["status"] == "unavailable" and empty["rows"] == []


@needs_db
def test_jobs_list_runs_providers_dq_and_flags(db):
    from app.api.db.models_ops import DataQuality, JobDefinition, JobRun
    from app.api.db.models_source import Provider

    client = _client(db)
    empty = client.get("/api/jobs").json()
    assert empty["rows"] == [] and empty["worker"]["status"] is None
    assert client.get("/api/jobs/NOPE/runs").status_code == 404
    with db() as s:
        s.add(
            JobDefinition(
                name="fred_daily", schedule="0 6 * * *", description="FRED daily"
            )
        )
        s.flush()
        ok_run = JobRun(
            definition="fred_daily",
            started_at=NOW,
            finished_at=NOW + dt.timedelta(seconds=12),
            status="succeeded",
            counts={"rows": 3},
            idempotency_key="k1",
        )
        failed_run = JobRun(
            definition="fred_daily",
            started_at=NOW + dt.timedelta(hours=1),
            finished_at=NOW + dt.timedelta(hours=1, seconds=2),
            status="failed",
            error="HTTP 503",
            idempotency_key="k2",
        )
        s.add_all([ok_run, failed_run])
        s.flush()
        s.add(
            DataQuality(
                run_id=ok_run.id, flag="stale_price", detail="x", created_at=NOW
            )
        )
        s.add(
            Provider(
                code="fred",
                name="FRED",
                kind="official",
                enabled=True,
                rate_limit_per_second=Decimal("2"),
            )
        )
        s.commit()
    jobs = client.get("/api/jobs").json()
    row = jobs["rows"][0]
    assert row["name"] == "fred_daily" and row["last_result"] == "FAILED: HTTP 503"
    assert jobs["worker"]["status"] is None and jobs["worker"]["reason"]
    runs = client.get("/api/jobs/fred_daily/runs?limit=20").json()["rows"]
    assert [r["status"] for r in runs] == ["failed", "succeeded"]
    assert runs[1]["duration_s"] == 12.0
    assert client.get("/api/jobs/providers").json()["rows"][0]["status"] == "enabled"
    dq = client.get("/api/jobs/dq").json()["rows"]
    assert dq == [
        {
            "flag": "stale_price",
            "count": 1,
            "oldest": NOW.isoformat(),
            "example_link": None,
        }
    ]


def test_jobs_flags_reflect_env_read_only(monkeypatch):
    monkeypatch.setenv("NOTIFY_OUTBOUND_ENABLED", "1")
    client = TestClient(create_app(session_factory=None), client=LAN)
    rows = {r["name"]: r["on"] for r in client.get("/api/jobs/flags").json()["rows"]}
    assert rows == {
        "NOTIFY_OUTBOUND_ENABLED": True,
        "AI_RUNNER_ENABLED": False,
        "AI_API_ADAPTER_ENABLED": False,
        "BOND_CREDIT_SPREAD_ENABLED": False,
    }


def test_geo_style_rewrites_tile_urls_to_proxy_and_passes_the_rest():
    gis_style = {
        "version": 8,
        "sources": {
            "county": {
                "type": "vector",
                "tiles": ["http://gis.invalid/api/tiles/county/{z}/{x}/{y}.pbf"],
            }
        },
        "layers": [{"id": "fill", "type": "fill", "source": "county"}],
    }
    client = _geo_client(FakeGeo(gis_style))
    r = client.get("/api/geo/style")
    assert r.status_code == 200
    body = r.json()
    assert body["sources"]["county"]["tiles"] == [
        "/api/geo/tiles/county/{z}/{x}/{y}.mvt"
    ]
    assert body["layers"] == gis_style["layers"]


def test_geo_style_refuses_a_non_proxied_absolute_url():
    gis_style = {
        "version": 8,
        "glyphs": "http://gis.invalid/fonts/{fontstack}/{range}.pbf",
    }
    r = _geo_client(FakeGeo(gis_style)).get("/api/geo/style")
    assert r.status_code == 503
    assert r.json()["reason"].startswith("GIS unavailable")


def test_geo_style_down_is_503_with_reason():
    r = _geo_client(FakeGeo(GeoUnavailable("style", "unreachable"))).get(
        "/api/geo/style"
    )
    assert r.status_code == 503 and r.json()["kind"] == "unreachable"


def test_geo_features_shapes_properties_to_field_value_rows():
    fake = FakeGeo(
        {"properties": {"name": "Los Angeles", "pop": 3898747, "note": None}}
    )
    r = _geo_client(fake).get("/api/geo/features/county/06037")
    assert r.status_code == 200
    assert r.json() == {
        "attributes": [
            {"field": "name", "value": "Los Angeles"},
            {"field": "pop", "value": "3898747"},
            {"field": "note", "value": ""},
        ]
    }
    assert fake.calls[0][0] == "feature_attributes"
    assert fake.calls[0][1] == ("county", "06037")


def test_geo_features_down_is_503_and_a_non_mapping_payload_is_refused():
    down = _geo_client(FakeGeo(GeoUnavailable("feature_attributes", "timeout"))).get(
        "/api/geo/features/county/06037"
    )
    assert down.status_code == 503 and down.json()["kind"] == "timeout"
    odd = _geo_client(FakeGeo([1, 2, 3])).get("/api/geo/features/county/06037")
    assert odd.status_code == 503 and odd.json()["kind"] == "bad_response"
