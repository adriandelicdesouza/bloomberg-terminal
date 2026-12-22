from platform_data.source_status import SOURCE_STATUS, is_enabled


def test_unverified_and_excluded_sources_are_never_enabled():
    for key, row in SOURCE_STATUS.items():
        if row.status in {"unverified", "excluded"}:
            assert row.enabled is False, key
            assert is_enabled(key) is False


def test_enabled_sources_have_a_rate_limit_note():
    for key, row in SOURCE_STATUS.items():
        if row.enabled:
            assert row.rate_limit, key


def test_unknown_source_is_not_enabled():
    assert is_enabled("no-such-source") is False


def test_imf_has_no_adapter_module():
    import importlib.util

    assert importlib.util.find_spec("platform_data.adapters.imf") is None
