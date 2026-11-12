"""The nd_geometry cache location is absolute and does not follow the working directory (issue #21)."""

from pathlib import Path

from nd_geometry import company
from nd_geometry.filings import DEFAULT_CACHE_DIR, cached_get


def test_default_cache_dir_is_absolute_and_inside_the_repository():
    assert DEFAULT_CACHE_DIR.is_absolute()
    repo = Path(__file__).resolve().parents[1]
    assert DEFAULT_CACHE_DIR == repo / ".cache"  # ND_CACHE_DIR is unset under test


def test_company_defaults_use_the_absolute_cache_dir():
    default = company.analyse_company.__kwdefaults__["cache_dir"]
    assert default == DEFAULT_CACHE_DIR
    assert Path(default).is_absolute()


def test_cached_get_writes_where_it_is_told_regardless_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "elsewhere"
    body = cached_get("https://example.invalid/x", fetch=lambda url: b"payload", cache_dir=target)
    assert body == b"payload"
    assert any(target.iterdir())
    assert not (tmp_path / ".cache").exists()
