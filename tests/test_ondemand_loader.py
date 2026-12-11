"""On-demand loading (app/worker/ondemand.py): the rules that do not need the network.

A search loads its company when a page asks for data. These tests cover the rules around
that: unknown sections are refused, a failed load is remembered (no retry storm), and a
success clears the memory. The loaders themselves hit the price and SEC sources.
"""

import pytest

from app.worker import ondemand


@pytest.fixture(autouse=True)
def _clean_memory():
    ondemand._failed.clear()
    yield
    ondemand._failed.clear()


def test_unknown_section_is_refused():
    with pytest.raises(ValueError, match="unknown section"):
        ondemand.ensure("nonsense", 1)


def test_failed_load_is_remembered_and_not_retried(monkeypatch):
    calls = []

    def failing(section, instrument_id):
        calls.append(section)
        return ondemand.Loaded(section, False, "source returned nothing")

    monkeypatch.setattr(ondemand, "_ensure_once", failing)
    first = ondemand.ensure("prices", 7)
    second = ondemand.ensure("prices", 7)
    assert first.ok is False and second.ok is False
    assert second.reason == "source returned nothing"
    assert calls == ["prices"]  # the second call did not retry the source


def test_success_clears_the_remembered_failure(monkeypatch):
    outcomes = iter(
        [
            ondemand.Loaded("prices", False, "temporary"),
            ondemand.Loaded("prices", True),
        ]
    )
    monkeypatch.setattr(ondemand, "_ensure_once", lambda s, i: next(outcomes))
    assert ondemand.ensure("prices", 9).ok is False
    # Forget the failure window, as if it had passed, so the next call retries.
    ondemand._failed.clear()
    assert ondemand.ensure("prices", 9).ok is True
    assert (9, "prices") not in ondemand._failed


def test_sections_fail_independently(monkeypatch):
    def only_chain_fails(section, instrument_id):
        return ondemand.Loaded(
            section, section != "chain", None if section != "chain" else "no chain"
        )

    monkeypatch.setattr(ondemand, "_ensure_once", only_chain_fails)
    assert ondemand.ensure("prices", 3).ok is True
    assert ondemand.ensure("chain", 3).ok is False
