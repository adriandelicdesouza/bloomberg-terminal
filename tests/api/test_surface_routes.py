"""Route tests for the volatility surface routes (#215).

Each route has ok, unavailable and empty paths. Data is stored synthetic
snapshots: the grid and metrics are written as they would be by the fit (#108)
and metrics (#109) jobs. IV rank is warming up until 252 metrics days exist.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.api.db.models_pf import WatchlistItem
from tests.api.conftest import (
    add_close,
    add_contract,
    add_grid,
    add_metrics,
    add_snapshot,
    add_stock,
    add_surface,
    add_surface_input,
    needs_db,
)

pytestmark = needs_db

BUCKETS = ["10P", "25P", "50", "25C", "10C"]


def _today() -> dt.date:
    return dt.date.today()


def _yesterday() -> dt.date:
    return _today() - dt.timedelta(days=1)


def _grid(s, stock, day, term_iv: dict[str, dict[str, str]]) -> None:
    for tenor, buckets in term_iv.items():
        for bucket, iv in buckets.items():
            add_grid(s, stock, day, tenor, bucket, iv)


FLAT_1M = {"10P": "0.27", "25P": "0.25", "50": "0.23", "25C": "0.24", "10C": "0.26"}
FLAT_3M = {"10P": "0.28", "25P": "0.26", "50": "0.25", "25C": "0.25", "10C": "0.27"}


def _seed_grid(session_factory, sym: str):
    with session_factory() as s:
        stock = add_stock(s, sym)
        _grid(s, stock, _yesterday(), {"1M": FLAT_1M, "3M": FLAT_3M})
        add_metrics(
            s,
            stock,
            _yesterday(),
            iv30=Decimal("0.23"),
            iv90=Decimal("0.25"),
            hv20=Decimal("0.20"),
            rr25=Decimal("0.02"),
            fly25=Decimal("0.01"),
            term_ratio=Decimal("1.0870"),
            expected_move=[
                {
                    "tenor": "1M",
                    "expiry": "2027-01-15",
                    "move_pct": "0.0650",
                    "move_abs": "6.50",
                }
            ],
        )
        s.commit()
        return stock.id


# ---- grid ----


def test_grid_ok_returns_tenors_by_delta_with_legend(client, session_factory):
    _seed_grid(session_factory, "SRFGRID")
    body = client.get("/api/surface/SRFGRID").json()
    assert body["status"] == "ok"
    assert body["rows"] == ["1M", "3M"]
    assert body["cols"] == BUCKETS
    assert body["cells"][0][2] == {
        "status": "ok",
        "value": "0.23000000",
        "source": "test-grid",
        "as_of": _yesterday().isoformat(),
        "flags": [],
    }
    assert body["legend"] == {"min": "0.2300000000", "max": "0.2800000000"}
    assert body["header"]["iv30"]["status"] == "ok"
    assert body["header"]["iv_rank"]["status"] == "warming_up"


def test_grid_unavailable_without_grid_keeps_header(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFNOGRID")
        add_metrics(s, stock, _yesterday(), iv30=Decimal("0.21"))
        s.commit()
    body = client.get("/api/surface/SRFNOGRID").json()
    assert body["status"] == "unavailable"
    assert body["reason"] == "No chain snapshot stored yet"
    assert body["cells"] == []
    assert body["header"]["iv30"]["status"] == "ok"


def test_grid_unknown_security_and_moneyness_without_surface(client, session_factory):
    assert (
        client.get("/api/surface/NOSUCHSRF").json()["reason"]
        == "unknown security NOSUCHSRF"
    )
    _seed_grid(session_factory, "SRFAXIS")
    body = client.get("/api/surface/SRFAXIS?axis=moneyness").json()
    assert body["status"] == "unavailable"
    assert body["reason"] == "No chain snapshot stored yet"


def test_moneyness_grid_evaluates_stored_svi(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFMNY")
        surf = add_surface(
            s,
            stock,
            dt.datetime.combine(_yesterday(), dt.time(16, 30), tzinfo=dt.UTC),
        )
        # Flat total variance 0.04 at T = 0.25 (b = 0): IV = sqrt(0.04 / 0.25) = 0.4.
        surf.params = {
            "model": "svi",
            "slices": [
                {
                    "expiry_years": 0.25,
                    "params": {"a": 0.04, "b": 0.0, "rho": 0.0, "m": 0.0, "sigma": 0.1},
                    "log_moneyness": [-0.1, 0.0, 0.1],
                    "total_variance": [0.04, 0.04, 0.04],
                },
                {"expiry_years": 0.5, "params": None},
            ],
        }
        s.commit()
    body = client.get("/api/surface/SRFMNY?axis=moneyness").json()
    assert body["status"] == "ok"
    assert body["cols"][3] == "100%"
    assert len(body["rows"]) == 1
    cell = body["cells"][0][3]
    assert cell["status"] == "ok"
    assert Decimal(cell["value"]) == Decimal("0.4")
    assert Decimal(body["atm"][0]) == Decimal("0.4")
    assert [q["x"] for q in body["quotes"]] == ["90.48", "100.00", "110.52"]
    assert {q["row"] for q in body["quotes"]} == {0}
    # 80%, 90% and 120% of the forward lie outside the quoted 90.5 to 110.5 range.
    assert body["extrapolated"][0] == [True, True, False, False, False, False, True]


def test_moneyness_grid_reads_raw_interp_points(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFRAW")
        surf = add_surface(
            s,
            stock,
            dt.datetime.combine(_yesterday(), dt.time(16, 30), tzinfo=dt.UTC),
        )
        surf.model = "raw_interp"
        surf.params = {
            "model": "raw_interp",
            "slices": [
                {
                    "expiry_years": 0.25,
                    "params": None,
                    "log_moneyness": [-0.1, 0.0, 0.1],
                    "total_variance": [0.05, 0.04, 0.05],
                }
            ],
        }
        s.commit()
    body = client.get("/api/surface/SRFRAW?axis=moneyness").json()
    assert body["status"] == "ok"
    atm = body["cells"][0][3]
    assert Decimal(atm["value"]) == Decimal("0.4")
    # 80% of the forward is outside the quoted range: unavailable, not extrapolated.
    assert body["cells"][0][0]["status"] == "unavailable"


def test_past_as_of_is_cacheable(client, session_factory):
    _seed_grid(session_factory, "SRFCACHE")
    r = client.get(f"/api/surface/SRFCACHE?asof={_yesterday().isoformat()}")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=86400, immutable"
    live = client.get("/api/surface/SRFCACHE")
    assert "immutable" not in live.headers.get("cache-control", "")


# ---- IV rank warming up ----


def test_iv_rank_warms_up_until_one_year_of_history(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFWARM")
        for i in range(10):
            add_metrics(
                s,
                stock,
                _today() - dt.timedelta(days=i + 1),
                iv30=Decimal("0.2"),
                iv_rank=Decimal("0.4"),
                iv_percentile=Decimal("0.5"),
            )
        s.commit()
    body = client.get("/api/surface/SRFWARM").json()
    assert body["header"]["iv_rank"]["status"] == "warming_up"
    assert body["header"]["iv_rank"]["reason"] == "IV rank warming up (10 of 252 days)"
    assert body["header"]["iv_pctl"]["status"] == "warming_up"


def test_iv_rank_ok_once_a_year_is_stored(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFRANK")
        for i in range(252):
            add_metrics(
                s,
                stock,
                _today() - dt.timedelta(days=i + 1),
                iv30=Decimal("0.2"),
                iv_rank=Decimal("0.41"),
                iv_percentile=Decimal("0.47"),
            )
        s.commit()
    body = client.get("/api/surface/SRFRANK").json()
    assert body["header"]["iv_rank"]["status"] == "ok"
    assert float(body["header"]["iv_rank"]["value"]) == pytest.approx(0.41)
    assert float(body["header"]["iv_pctl"]["value"]) == pytest.approx(0.47)


# ---- term ----


def test_term_ok_structure_and_ratio(client, session_factory):
    _seed_grid(session_factory, "SRFTERM")
    body = client.get("/api/surface/SRFTERM/term").json()
    assert body["status"] == "ok"
    assert [t["tenor"] for t in body["term"]] == ["1M", "3M"]
    assert float(body["term"][1]["years"]) == pytest.approx(0.25)
    assert body["structure"]["value"] == "Contango"
    assert float(body["ratio_3m_30d"]["value"]) == pytest.approx(0.25 / 0.23, rel=1e-5)
    assert float(body["spread_pts"]["value"]) == pytest.approx(2.0)
    assert [p["x_label"] for p in body["smile"]] == BUCKETS


def test_term_unavailable_without_grid(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFTERMNO")
        s.commit()
    body = client.get("/api/surface/SRFTERMNO/term").json()
    assert body["status"] == "unavailable"
    assert body["term"] == []
    assert body["structure"]["status"] == "unavailable"


# ---- implied vs realized ----


def test_ivhv_ok_with_measures_and_series(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFIVHV")
        for i in range(3):
            add_metrics(
                s,
                stock,
                _today() - dt.timedelta(days=i + 1),
                iv30=Decimal("0.24"),
                hv20=Decimal("0.20"),
            )
        s.commit()
    body = client.get("/api/surface/SRFIVHV/ivhv?lookback=1Y").json()
    assert body["status"] == "ok"
    measures = {m["label"]: m["value"] for m in body["measures"]}
    assert float(measures["IV 30d ATM"]["value"]) == pytest.approx(0.24)
    assert float(measures["IV - HV"]["value"]) == pytest.approx(0.04)
    assert measures["IV rank"]["status"] == "warming_up"
    assert len(body["series"]["iv30"]) == 3


def test_ivhv_unavailable_without_metrics(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFIVHVNO")
        s.commit()
    body = client.get("/api/surface/SRFIVHVNO/ivhv").json()
    assert body["status"] == "unavailable"
    assert body["measures"] == []


# ---- smile ----


def test_smile_ok_and_unknown_tenor_is_empty(client, session_factory):
    _seed_grid(session_factory, "SRFSMILE")
    body = client.get("/api/surface/SRFSMILE/smile?terms=3M,9Y").json()
    assert body["status"] == "ok"
    terms = {t["label"]: t for t in body["terms"]}
    assert [p["x_label"] for p in terms["3M"]["points"]] == BUCKETS
    assert float(terms["3M"]["points"][2]["iv"]["value"]) == pytest.approx(0.25)
    assert terms["9Y"]["points"] == []
    assert terms["9Y"]["reason"] == "no stored grid for tenor 9Y"


def test_smile_unavailable_without_grid(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFSMILENO")
        s.commit()
    body = client.get("/api/surface/SRFSMILENO/smile").json()
    assert body["status"] == "unavailable"


# ---- skew ----


def test_skew_ok_from_grid_and_metrics(client, session_factory):
    with session_factory() as s:
        stock = add_stock(s, "SRFSKEW")
        day = _yesterday()
        _grid(
            s,
            stock,
            day,
            {
                "1M": {
                    "10P": "0.30",
                    "25P": "0.26",
                    "50": "0.23",
                    "25C": "0.24",
                    "10C": "0.25",
                },
            },
        )
        add_metrics(s, stock, day, rr25=Decimal("-0.02"), fly25=Decimal("0.01"))
        s.commit()
    body = client.get("/api/surface/SRFSKEW/skew").json()
    assert body["status"] == "ok"
    now = body["now"][0]
    assert now["tenor"] == "1M"
    assert float(now["rr25"]["value"]) == pytest.approx(-0.02)
    assert float(now["bf25"]["value"]) == pytest.approx(0.25 - 0.23)
    assert float(now["rr10"]["value"]) == pytest.approx(-0.05)
    assert body["series"]["rr25"] and body["series"]["bf25"]


def test_skew_unavailable_without_grid_or_metrics(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFSKEWNO")
        s.commit()
    body = client.get("/api/surface/SRFSKEWNO/skew").json()
    assert body["status"] == "unavailable"
    assert body["now"] == []


# ---- forwards and dividends ----


def _seed_surface(session_factory, sym: str, expiry: dt.date, schedule=None):
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        stock = add_stock(s, sym)
        surface = add_surface(s, stock, now)
        add_surface_input(
            s,
            surface,
            expiry,
            parity_residual=Decimal("0.01"),
            rate=Decimal("0.0431"),
            rate_curve_date=_yesterday(),
            dividend_schedule=schedule,
            borrow=Decimal("0.003"),
        )
        s.commit()


def test_forwards_ok_per_expiry(client, session_factory):
    expiry = _today() + dt.timedelta(days=60)
    _seed_surface(session_factory, "SRFFWD", expiry)
    body = client.get("/api/surface/SRFFWD/forwards").json()
    assert body["status"] == "ok"
    row = body["rows"][0]
    assert row["expiry"] == expiry.isoformat()
    assert float(row["forward"]["value"]) == pytest.approx(100.5)
    assert row["parity_residual"]["status"] == "ok"
    assert row["strikes_used"] == 2
    assert float(row["rate"]["value"]) == pytest.approx(0.0431)


def test_forwards_unavailable_without_surface(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFFWDNO")
        s.commit()
    body = client.get("/api/surface/SRFFWDNO/forwards").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []


def test_dividends_ok_lists_schedule_entries(client, session_factory):
    expiry = _today() + dt.timedelta(days=60)
    schedule = [
        {
            "ex_date": "2027-01-15",
            "amount": "0.25",
            "kind": "announced",
            "source": "test-div",
        }
    ]
    _seed_surface(session_factory, "SRFDIV", expiry, schedule=schedule)
    body = client.get("/api/surface/SRFDIV/dividends").json()
    assert body["status"] == "ok"
    row = body["rows"][0]
    assert float(row["implied_yield"]["value"]) == pytest.approx(0.01)
    assert row["entries"][0]["ex_date"] == "2027-01-15"
    assert row["entries"][0]["amount"]["value"] == "0.25"
    assert row["entries"][0]["kind"] == "announced"


def test_dividends_entry_without_amount_is_unavailable(client, session_factory):
    expiry = _today() + dt.timedelta(days=60)
    _seed_surface(
        session_factory,
        "SRFDIVNA",
        expiry,
        schedule=[{"ex_date": "2027-01-15", "amount": None, "kind": "projected"}],
    )
    entry = client.get("/api/surface/SRFDIVNA/dividends").json()["rows"][0]["entries"][
        0
    ]
    assert entry["amount"]["status"] == "unavailable"


def test_dividends_unavailable_without_surface(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFDIVNO")
        s.commit()
    body = client.get("/api/surface/SRFDIVNO/dividends").json()
    assert body["status"] == "unavailable"


# ---- prices ----


def test_prices_ok_from_latest_snapshot(client, session_factory):
    now = dt.datetime.now(dt.UTC)
    expiry = _today() + dt.timedelta(days=60)
    with session_factory() as s:
        stock = add_stock(s, "SRFPRICE")
        c = add_contract(s, stock, "100", "C", expiry)
        add_snapshot(
            s,
            stock,
            c,
            now,
            "5.00",
            "5.20",
            last=Decimal("5.10"),
            volume=Decimal("120"),
            open_interest=Decimal("900"),
        )
        s.commit()
    body = client.get(
        f"/api/surface/SRFPRICE/prices?expiry={expiry.isoformat()}"
    ).json()
    assert body["status"] == "ok"
    row = body["rows"][0]
    assert row["label"] == "100C"
    assert float(row["mid"]["value"]) == pytest.approx(5.1)
    assert row["quote_status"]["value"] == "ok"
    assert row["open_interest"]["value"] == "900.0000"


def test_prices_unavailable_without_snapshot_and_empty_for_other_expiry(
    client, session_factory
):
    expiry = _today() + dt.timedelta(days=60)
    with session_factory() as s:
        add_stock(s, "SRFPRICENO")
        s.commit()
    none = client.get(
        f"/api/surface/SRFPRICENO/prices?expiry={expiry.isoformat()}"
    ).json()
    assert none["status"] == "unavailable"
    assert none["reason"] == "No chain snapshot stored yet"
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        stock = add_stock(s, "SRFPRICEEMPTY")
        c = add_contract(s, stock, "100", "C", expiry)
        add_snapshot(s, stock, c, now, "5.00", "5.20")
        s.commit()
    other = client.get(
        "/api/surface/SRFPRICEEMPTY/prices?expiry="
        f"{(expiry + dt.timedelta(days=30)).isoformat()}"
    ).json()
    assert other["status"] == "unavailable"
    assert other["rows"] == []


# ---- expected move, dates ----


def test_expected_move_ok(client, session_factory):
    _seed_grid(session_factory, "SRFEM")
    body = client.get("/api/surface/SRFEM/expected-move").json()
    assert body["status"] == "ok"
    assert body["rows"][0]["expiry"] == "2027-01-15"
    assert float(body["rows"][0]["move_pct"]["value"]) == pytest.approx(0.065)


def test_expected_move_unavailable_without_metrics(client, session_factory):
    with session_factory() as s:
        add_stock(s, "SRFEMNO")
        s.commit()
    body = client.get("/api/surface/SRFEMNO/expected-move").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []


def test_dates_ok_newest_first_and_empty(client, session_factory):
    _seed_grid(session_factory, "SRFDATES")
    body = client.get("/api/surface/SRFDATES/dates").json()
    assert body["status"] == "ok"
    assert body["dates"] == [_yesterday().isoformat()]
    with session_factory() as s:
        add_stock(s, "SRFDATESNO")
        s.commit()
    empty = client.get("/api/surface/SRFDATESNO/dates").json()
    assert empty["status"] == "unavailable"
    assert empty["dates"] == []


# ---- rich / cheap ----


def test_richcheap_ok_for_watchlist_with_pending_rule(client, session_factory):
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        stock = add_stock(s, "SRFRICH")
        add_metrics(
            s,
            stock,
            _yesterday(),
            iv30=Decimal("0.23"),
            hv20=Decimal("0.20"),
            rr25=Decimal("0.02"),
            iv90=Decimal("0.25"),
            term_ratio=Decimal("1.08"),
        )
        add_close(s, stock, _yesterday(), "150")
        s.add(WatchlistItem(instrument_id=stock.id, added_at=now))
        s.commit()
    body = client.get("/api/surface/richcheap?universe=watchlist").json()
    assert body["status"] == "ok"
    row = next(r for r in body["rows"] if r["symbol"] == "SRFRICH")
    assert row["iv30"]["value"] == "0.23000000"
    assert row["iv_hv"]["value"] == "1.1500"
    assert row["ivr"]["status"] == "warming_up"
    # 30-90 and 25D skew are in vol points: (IV90 - IV30) x 100 and rr25 x 100.
    assert row["skew_25d"]["value"] == "2.00"
    assert row["term_30_90"]["value"] == "2.00"
    # IV rank is warming up, so the IV30/HV20 fallback decides: 1.15 is Fair.
    assert row["rich_cheap"]["status"] == "ok"
    assert row["rich_cheap"]["value"] == "Fair"


@pytest.mark.parametrize(
    ("iv30", "hv20", "label"),
    [("0.30", "0.20", "Rich"), ("0.18", "0.20", "Cheap"), ("0.20", "0.20", "Fair")],
)
def test_richcheap_fallback_thresholds(client, session_factory, iv30, hv20, label):
    sym = f"SRFRC{label[0]}{iv30[-2:]}"
    with session_factory() as s:
        stock = add_stock(s, sym)
        add_metrics(s, stock, _yesterday(), iv30=Decimal(iv30), hv20=Decimal(hv20))
        add_close(s, stock, _yesterday(), "100")
        s.add(WatchlistItem(instrument_id=stock.id, added_at=dt.datetime.now(dt.UTC)))
        s.commit()
    body = client.get("/api/surface/richcheap?universe=watchlist").json()
    row = next(r for r in body["rows"] if r["symbol"] == sym)
    assert row["rich_cheap"]["value"] == label


def test_rich_cheap_prefers_iv_rank_when_stored():
    from app.api.routers.surface import _rich_cheap

    day = dt.date(2026, 12, 8)
    rank = {"status": "ok", "value": "82"}
    cheap_hv = {"status": "ok", "value": "0.80"}
    assert _rich_cheap(rank, cheap_hv, "t", day)["value"] == "Rich"
    low = {"status": "ok", "value": "12"}
    assert (
        _rich_cheap(low, {"status": "ok", "value": "1.5"}, "t", day)["value"] == "Cheap"
    )
    mid = {"status": "ok", "value": "50"}
    assert _rich_cheap(mid, cheap_hv, "t", day)["value"] == "Fair"
    warming = {"status": "warming_up"}
    gone = {"status": "unavailable"}
    assert _rich_cheap(warming, gone, "t", day)["status"] == "unavailable"


def test_richcheap_expected_move_uses_expiry_nearest_30_days(client, session_factory):
    now = dt.datetime.now(dt.UTC)
    day = _yesterday()
    with session_factory() as s:
        stock = add_stock(s, "SRFEM")
        add_metrics(
            s,
            stock,
            day,
            iv30=Decimal("0.23"),
            hv20=Decimal("0.20"),
            expected_move=[
                {
                    "expiry": (day + dt.timedelta(days=7)).isoformat(),
                    "move_pct": "0.03",
                },
                {
                    "expiry": (day + dt.timedelta(days=31)).isoformat(),
                    "move_pct": "0.07",
                },
                {
                    "expiry": (day + dt.timedelta(days=90)).isoformat(),
                    "move_pct": "0.12",
                },
            ],
        )
        add_close(s, stock, day, "150")
        s.add(WatchlistItem(instrument_id=stock.id, added_at=now))
        s.commit()
    body = client.get("/api/surface/richcheap?universe=watchlist").json()
    row = next(r for r in body["rows"] if r["symbol"] == "SRFEM")
    assert row["exp_move_1m"]["status"] == "ok"
    assert row["exp_move_1m"]["value"] == "0.07"


def test_richcheap_empty_holdings_is_unavailable(client):
    body = client.get("/api/surface/richcheap?universe=holdings").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []


def test_richcheap_rejects_unknown_universe(client):
    r = client.get("/api/surface/richcheap?universe=planets")
    assert r.status_code == 422


def test_tenor_key_orders_by_length_not_alphabetically():
    from app.api.routers.surface import _tenor_key

    tenors = ["1Y", "6M", "1W", "3M", "1M", "2W"]
    assert sorted(tenors, key=_tenor_key) == ["1W", "2W", "1M", "3M", "6M", "1Y"]
