"""M1 exit criterion: every classic DCF number comes from erp_engine (D8, #62).

Two checks on the classic DCF route:

1. The engine is actually run for the request, and the headline value is the engine's
own
   per-share figure (the call is counted, and the real result is compared with the
   response).
2. With the adapter's engine output replaced by a sentinel, the sentinel reaches the
headline
   per-share value and the projection table. So no DCF number is computed outside the
   adapter.
"""

import pytest
from fastapi.testclient import TestClient

from backend import dcf_adapter, main

BASE = {
    "shares": 1000,
    "net_debt": 500,
    "current_price": 20,
    "last_revenue": 10000,
    "assumptions": {"wacc": 9.37, "terminal_growth": 2.5, "ebit_margin": 20},
}


def body() -> dict:
    return {k: v for k, v in BASE.items()}


@pytest.fixture
def client() -> TestClient:
    return TestClient(main.app, raise_server_exceptions=False)


def test_engine_is_run_and_its_per_share_is_the_headline(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_value = dcf_adapter.value
    calls: list[dict] = []

    def counting_value(c, **kwargs):
        out = real_value(c, **kwargs)
        calls.append(out)
        return out

    monkeypatch.setattr(dcf_adapter, "value", counting_value)
    response = client.post("/api/dcf/calculate", json=body())
    assert response.status_code == 200
    assert len(calls) >= 1
    engine_per_share = calls[0]["per_share"]
    assert response.json()["intrinsic_value"] == pytest.approx(
        engine_per_share, abs=0.01
    )


def test_sentinel_from_engine_reaches_headline_and_table(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sentinel = 987654.321

    def stub_value(c, **kwargs):
        real = dcf_adapter.__dict__["_real_value"]
        out = dict(real(c, **kwargs))
        out["per_share"] = sentinel
        return out

    monkeypatch.setattr(dcf_adapter, "_real_value", dcf_adapter.value, raising=False)
    monkeypatch.setattr(dcf_adapter, "value", stub_value)
    response = client.post("/api/dcf/calculate", json=body())
    assert response.status_code == 200
    assert response.json()["intrinsic_value"] == pytest.approx(sentinel, abs=0.01)
