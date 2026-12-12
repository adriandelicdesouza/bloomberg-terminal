"""Ownership job (#606): the pure rules, no network and no database."""

import datetime as dt
import io
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from platform_data.adapters.sec_13f import find_cusip_by_issuer, normalize_issuer
from platform_data.records import Holding13F

from app.worker import ondemand, ownership
from app.worker.jobs import REGISTRY

NOW = dt.datetime(2026, 12, 12, tzinfo=dt.UTC)


def _row(acc, filed, shares, value, filer="0000111111", put_call=None):
    return Holding13F(
        source="sec_edgar_13f",
        cusip="037833100",
        instrument="1",
        filer_cik=filer,
        filer_name="ALPHA",
        accession=acc,
        form_type="13F-HR",
        period=dt.date(2026, 9, 30),
        filed=filed,
        shares=Decimal(shares) if shares is not None else None,
        shares_type="SH",
        put_call=put_call,
        value=Decimal(value) if value is not None else None,
        source_url="u",
        retrieved_at=NOW,
        flags=frozenset(),
    )


def test_aggregate_sums_latest_accession_only():
    rows = [
        _row("A1", dt.date(2026, 11, 1), 100, 1000),
        _row("A2", dt.date(2026, 11, 20), 60, 600),
        _row("A2", dt.date(2026, 11, 20), 40, 400),
        _row("A3", dt.date(2026, 11, 2), None, 5, filer="0000222222"),
    ]
    out = ownership.aggregate_13f(rows)
    assert len(out) == 1
    assert out[0].shares == Decimal(100) and out[0].value == Decimal(1000)
    assert out[0].accession == "A2"


def test_normalize_issuer():
    assert normalize_issuer("Apple Inc.") == normalize_issuer("APPLE INC") == "APPLE"
    assert normalize_issuer("The Microsoft Corporation") == "MICROSOFT"


def _zip(tmp_path: Path, lines: list[tuple[str, str]]) -> Path:
    cols = "ACCESSION_NUMBER\tCUSIP\tVALUE\tSSHPRNAMT\tSSHPRNAMTTYPE\tPUTCALL"
    info = cols + "\tNAMEOFISSUER\n"
    for i, (cusip, name) in enumerate(lines):
        info += f"A{i}\t{cusip}\t1\t1\tSH\t\t{name}\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("INFOTABLE.tsv", info)
        zf.writestr("SUBMISSION.tsv", "ACCESSION_NUMBER\n")
        zf.writestr("COVERPAGE.tsv", "ACCESSION_NUMBER\n")
    p = tmp_path / "d.zip"
    p.write_bytes(buf.getvalue())
    return p


def test_cusip_resolved_only_when_clear(tmp_path):
    clear = _zip(tmp_path, [("037833100", "APPLE INC")] * 4)
    assert find_cusip_by_issuer(clear, "Apple Inc.") == ("037833100", 4)
    few = _zip(tmp_path, [("037833100", "APPLE INC")] * 2)
    assert find_cusip_by_issuer(few, "Apple Inc.") is None
    split = _zip(
        tmp_path, [("037833100", "ACME")] * 3 + [("594918104", "ACME CORP")] * 3
    )
    assert find_cusip_by_issuer(split, "Acme") is None


def test_job_registered_and_scheduled():
    assert ownership.NAME in REGISTRY
    sched = Path(__file__).parents[1] / "app/worker/schedule.toml"
    assert "ownership_refresh" in sched.read_text()


def test_dataset_urls_unset_means_none():
    assert ownership.dataset_urls({}) == []
    assert ownership.dataset_urls({"SEC_13F_DATASET_URLS": " a , b "}) == ["a", "b"]


def test_ownership_is_an_ondemand_section():
    assert "ownership" in ondemand.SECTIONS
    with pytest.raises(ValueError, match="unknown section"):
        ondemand.ensure("nonsense", 1)
