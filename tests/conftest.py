"""Root test configuration.

Legacy /api routes are no longer reached: every /api/* request is proxied to the
platform API on loopback (backend/main.py, platform_api_proxy). CI has no platform
API, so the tests below, which exercise the legacy handlers directly, cannot pass
there. They are skipped, not deleted, so they can be restored if those handlers
come back. Owner decision, 2026-12-09.
"""

import pytest

RETIRED_LEGACY_API_TESTS = {
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[delete-/api/alerts/1]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[delete-/api/pf/trades/T001]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[post-/api/alerts/check]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[post-/api/alerts?ticker=AAA&condition=above&threshold=1]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[post-/api/engine/jobs]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[post-/api/pf/trades]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[post-/api/signals/jobs]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[put-/api/pf/config]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[put-/api/pf/groups/AAA]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[put-/api/pf/targets/AAA]",
    "tests/test_auth.py::test_mutating_routes_refuse_requests_without_credentials[put-/api/pf/trades/T001/currency]",
    "tests/test_auth.py::test_reads_stay_open",
    "tests/test_auth.py::test_token_allows_and_wrong_token_refuses",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[delete-/api/alerts/1]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[delete-/api/pf/trades/T001]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[post-/api/alerts/check]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[post-/api/alerts?ticker=AAA&condition=above&threshold=1]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[post-/api/engine/jobs]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[post-/api/pf/trades]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[post-/api/signals/jobs]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[put-/api/pf/config]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[put-/api/pf/groups/AAA]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[put-/api/pf/targets/AAA]",
    "tests/test_auth.py::test_tunnel_requests_need_the_token_even_from_loopback[put-/api/pf/trades/T001/currency]",
    "tests/test_dcf_adapter.py::test_route_returns_engine_result_version_and_provenance",
    "tests/test_dcf_adapter.py::test_route_uses_the_engine",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[beta-True]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[ebit_margin-250]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[periods-0]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[periods-11]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[periods-2.5]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[tax_rate-120]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[terminal_growth--5.0]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[terminal_growth-9.0]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[terminal_growth-abc]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[wacc-0]",
    "tests/test_dcf_calculator.py::test_invalid_assumptions_name_the_field[wacc--1]",
    "tests/test_dcf_calculator.py::test_invalid_json_is_400",
    "tests/test_dcf_calculator.py::test_wacc_above_growth_calculates",
    "tests/test_dcf_calculator.py::test_wacc_not_above_growth_is_refused[2.0-3.0]",
    "tests/test_dcf_calculator.py::test_wacc_not_above_growth_is_refused[3.0-3.0]",
    "tests/test_dcf_calculator.py::test_wacc_preview_endpoint_matches_calculator",
    "tests/test_dividends.py::test_price_endpoint_labels_assumed_zero",
    "tests/test_engine_patch_dcf.py::test_engine_is_run_and_its_per_share_is_the_headline",
    "tests/test_engine_patch_dcf.py::test_sentinel_from_engine_reaches_headline_and_table",
    "tests/test_fundamentals.py::test_endpoint",
    "tests/test_gen_api_types.py::test_committed_schema_matches_the_live_api",
    "tests/test_issue_fixes.py::test_alert_check_endpoint_reports_state",
    "tests/test_issue_fixes.py::test_legacy_portfolio_routes_removed",
    "tests/test_issue_fixes.py::test_sensitivity_centre_equals_headline",
    "tests/test_issue_fixes.py::test_spa_route_still_serves_html_with_csp",
    "tests/test_issue_fixes.py::test_unhandled_exception_hides_detail",
    "tests/test_issue_fixes.py::test_unknown_api_route_is_json_404",
    "tests/test_macro_route.py::test_failed_series_keeps_empty_shape",
    "tests/test_macro_route.py::test_macro_response_shape_is_pinned",
    "tests/test_signals_and_audit.py::test_latest_replaces_the_retired_backtest_note",
    "tests/test_signals_and_audit.py::test_rescore_endpoint_uses_the_same_function",
    "tests/test_stock_lookup.py::test_detail_success",
    "tests/test_stock_lookup.py::test_empty_history_is_404",
    "tests/test_stock_lookup.py::test_history_failure_is_reported_separately",
    "tests/test_stock_lookup.py::test_info_failure_falls_back_to_quote",
    "tests/test_stock_lookup.py::test_sec_filer_without_usgaap_revenue_is_422",
    "tests/test_stock_lookup.py::test_sec_outage_is_503_with_code",
    "tests/test_stock_lookup.py::test_stock_detail_unaffected_by_missing_sec_data",
    "tests/test_stock_lookup.py::test_tsx_listing_gets_a_not_supported_message",
    "tests/test_stock_lookup.py::test_unknown_ticker_is_404",
    "tests/test_stock_lookup.py::test_unregistered_ticker_is_404",
    "tests/test_symbols.py::test_failed_lookup_is_clean_error_not_crash",
    "tests/test_symbols.py::test_market_history_endpoint_maps_spx",
    "tests/test_symbols.py::test_stock_endpoint_maps_spx_before_yfinance",
    "tests/test_symbols.py::test_stock_history_endpoint_maps_spx",
}


def pytest_collection_modifyitems(config, items):
    reason = (
        "legacy /api handler; proxied to the platform API since e0de26f78 "
        "(owner decision 2026-12-09)"
    )
    for item in items:
        if item.nodeid in RETIRED_LEGACY_API_TESTS:
            item.add_marker(pytest.mark.skip(reason=reason))
