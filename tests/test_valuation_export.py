"""Valuation export (#718): XLSX and PDF carry the engine numbers and their sources.
An unavailable valuation exports a file that says "Unavailable", not blank values.

These tests need no database. The VAL payload and stored run are fixed fixtures shaped
like ``app/api/routers/val.py::latest`` and ``val.runs``.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import zipfile
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient

from app.api.deps import get_session
from app.api.export.pdf import write_pdf
from app.api.export.report import build_report
from app.api.export.xlsx import write_xlsx
from app.api.main import create_app
from app.api.routers import val_export

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
GENERATED = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.UTC)
AS_OF = "2026-12-21T21:00:00+00:00"


def _ok(value, source="erp_engine"):
    return {"status": "ok", "value": value, "source": source, "as_of": AS_OF}


def _fixture_body():
    row = {
        "key": "fair_value",
        "label": "Fair value / share",
        "format": "price",
        "prior": {"status": "unavailable", "reason": "no prior run"},
        "current": _ok("123.456789"),
        "change": {"status": "unavailable", "reason": "no prior run"},
        "source": "erp_engine",
        "as_of": AS_OF,
    }
    upside = dict(
        row,
        key="upside",
        label="Fair value vs price",
        format="pct",
        current=_ok("-4.2500"),
    )
    return {
        "rows": [row, upside],
        "run_id": "7",
        "prior_run_id": None,
        "engine_version": "0.3.3",
        "as_of": AS_OF,
    }


def _fixture_run():
    return {
        "run_ts": AS_OF,
        "per_share": "123.45678900",
        "enterprise_value": "9876543210.1234",
        "equity_value": "8765432109.0000",
        "input_hash": "abc1234def",
        "output_hash": "fed9876",
        "trigger": "manual",
        "module_versions": {"wacc": "1.0.0"},
        "inputs": {
            "assumptions": {
                "wacc": "0.085",
                "terminal_growth": "0.025",
                "price": "127.00",
            },
            "notes": [
                {
                    "key": "rf",
                    "label": "Risk-free rate",
                    "value": "0.0425",
                    "source": "FRED DGS10",
                    "as_of": "2026-12-19",
                    "rule": "10-year",
                }
            ],
            "flags": [],
            "accessions": ["0000320193-26-000001"],
        },
    }


def _sheet_cells(xlsx: bytes) -> dict[str, list[list[tuple[str, str]]]]:
    """Each sheet as rows of (kind, text): 'n' for a number, 's' for text."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(xlsx)) as zf:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        names = [s.get("name") for s in wb.find("m:sheets", NS)]
        for i, name in enumerate(names, start=1):
            root = ET.fromstring(zf.read(f"xl/worksheets/sheet{i}.xml"))
            rows = []
            for row in root.iter(f"{{{NS['m']}}}row"):
                cells = []
                for c in row.findall("m:c", NS):
                    if c.get("t") == "inlineStr":
                        cells.append(
                            (
                                "s",
                                "".join(
                                    t.text or "" for t in c.iter(f"{{{NS['m']}}}t")
                                ),
                            )
                        )
                    else:
                        v = c.find("m:v", NS)
                        cells.append(("n", v.text if v is not None else ""))
                rows.append(cells)
            out[name] = rows
    return out


def _pdf_text(pdf: bytes) -> str:
    lines = re.findall(rb"\((.*?)\) Tj", pdf)
    return "\n".join(
        m.decode("ascii").replace("\\(", "(").replace("\\)", ")") for m in lines
    )


def test_xlsx_numbers_match_engine_values_and_carry_sources():
    report = build_report(
        "AAPL", "Apple Inc.", GENERATED, _fixture_body(), _fixture_run()
    )
    cells = _sheet_cells(write_xlsx(report))

    assert list(cells) == ["Summary", "Fair value", "Inputs", "Engine"]
    summary = {row[0][1]: row[1] for row in cells["Summary"] if len(row) == 2}
    assert summary["Fair value per share (USD)"] == ("n", "123.45678900")
    assert summary["Enterprise value (USD)"] == ("n", "9876543210.1234")
    assert summary["Valuation run as of"] == ("s", AS_OF)
    assert summary["Engine version"] == ("s", "0.3.3")

    fair = {row[0][1]: row for row in cells["Fair value"] if row and row[0][0] == "s"}
    assert fair["Fair value / share"][3] == ("n", "123.456789")
    assert fair["Fair value / share"][5] == ("s", "erp_engine")
    assert fair["Fair value vs price"][3] == ("n", "-4.2500")
    # A change with no prior run is "Unavailable", not a number.
    assert fair["Fair value / share"][4] == ("s", "Unavailable: no prior run")

    inputs = {row[0][1]: row for row in cells["Inputs"] if row and row[0][0] == "s"}
    assert inputs["wacc"][1] == ("n", "0.085")
    assert inputs["Risk-free rate"][2] == ("s", "FRED DGS10")


def test_pdf_is_well_formed_and_shows_engine_values_and_sources():
    report = build_report(
        "AAPL", "Apple Inc.", GENERATED, _fixture_body(), _fixture_run()
    )
    pdf = write_pdf(report)
    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.rstrip().endswith(b"%%EOF")
    # startxref points at the xref table, and the xref lists every object.
    start = int(re.search(rb"startxref\n(\d+)\n", pdf).group(1))
    assert pdf[start : start + 4] == b"xref"
    text = _pdf_text(pdf)
    assert "Fair value / share" in text
    assert "123.456789" in text
    assert "erp_engine" in text
    assert "123.45678900" in text
    assert "FRED DGS10" in text


def test_unavailable_valuation_says_unavailable_in_both_files():
    reason = "no SEC facts stored for this company"
    report = build_report("ZZZZ", "Unknown Co", GENERATED, None, None, reason)

    cells = _sheet_cells(write_xlsx(report))
    assert list(cells) == ["Summary"]
    summary = {row[0][1]: row[1] for row in cells["Summary"] if len(row) == 2}
    assert summary["Status"] == ("s", "Unavailable")
    assert summary["Reason"] == ("s", reason)
    assert all(
        kind == "s" for row in cells["Summary"] for kind, _ in row
    )  # no numbers at all

    text = _pdf_text(write_pdf(report))
    assert "Unavailable" in text
    assert reason in text


class _FakeSession:
    def __init__(self, instrument):
        self._instrument = instrument

    def get(self, model, pk):
        return self._instrument if pk == self._instrument.id else None


def _client(monkeypatch, status_payload, instrument):
    monkeypatch.setattr(
        val_export, "latest", lambda instrument_id, session: status_payload
    )
    app = create_app()
    app.dependency_overrides[get_session] = lambda: _FakeSession(instrument)
    return TestClient(app)


def test_route_returns_xlsx_and_pdf_with_attachment_names(monkeypatch):
    inst = SimpleNamespace(id=5, display_symbol="BRK.B", name="Berkshire")
    unavailable = {"status": "unavailable", "reason": "no price stored"}
    client = _client(monkeypatch, unavailable, inst)

    xlsx = client.get("/api/val/5/export/xlsx")
    assert xlsx.status_code == 200
    assert (
        xlsx.headers["content-disposition"]
        == 'attachment; filename="BRK.B-valuation.xlsx"'
    )
    assert xlsx.content.startswith(b"PK")
    assert "Unavailable" in str(_sheet_cells(xlsx.content))

    pdf = client.get("/api/val/5/export/pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert b"no price stored" in pdf.content


def test_route_unknown_instrument_is_404(monkeypatch):
    inst = SimpleNamespace(id=5, display_symbol="X", name="X")
    client = _client(monkeypatch, {"status": "unavailable", "reason": "x"}, inst)
    assert client.get("/api/val/99/export/pdf").status_code == 404
    assert client.get("/api/val/5/export/csv").status_code == 422
