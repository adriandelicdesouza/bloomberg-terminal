"""Registers the ``live`` marker for adapter tests (network calls, skipped in CI)."""


def pytest_configure(config) -> None:  # type: ignore[no-untyped-def]
    config.addinivalue_line("markers", "live: calls the real provider over the network")
