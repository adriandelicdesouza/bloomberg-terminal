"""Regression: GET /api/pf/holdings must be the holdings handler.

PR 585 put a decorator on a helper, so the route pointed at ``_day_change`` and returned
422 (missing body). This checks the registered route's endpoint name.
"""

from app.api.routers import pf_holdings


def test_holdings_path_is_bound_to_the_holdings_handler():
    routes = [
        r
        for r in pf_holdings.router.routes
        if getattr(r, "path", None) == "/api/pf/holdings" and "GET" in r.methods
    ]
    assert len(routes) == 1
    assert routes[0].endpoint.__name__ == "holdings"
