from options_platform.web.app import IVRequest, PriceRequest, implied_vol, price


def _titles(resp):
    return [e["title"] for e in resp["explanations"]]


def test_european_price_explains_split_and_exercise():
    r = price(PriceRequest(spot=42, strike=40, t=0.5, rate=0.1, vol=0.2, option_type="call"))
    assert r["price"] == __import__("pytest").approx(4.76, abs=0.01)
    assert "Price split" in _titles(r)
    assert "European exercise" in _titles(r)


def test_american_put_explains_early_exercise_premium():
    r = price(
        PriceRequest(
            spot=50,
            strike=50,
            t=5 / 12,
            rate=0.10,
            vol=0.40,
            option_type="put",
            exercise="american",
            steps=300,
        )
    )
    assert "American vs European" in _titles(r)
    assert r["bsm_reference"] is not None


def test_market_comparison_direction_is_explained():
    r = price(
        PriceRequest(
            spot=42, strike=40, t=0.5, rate=0.1, vol=0.2, option_type="call", market_price=3.0
        )
    )
    assert "Model above market" in _titles(r)
    assert r["comparison"]["price_gap"] > 0


def test_iv_failure_returns_none_with_reason():
    r = implied_vol(
        IVRequest(market_price=0.5, spot=42, strike=40, t=0.5, rate=0.1, option_type="call")
    )
    assert r["iv"] is None
    assert "No implied vol" in _titles(r)


def test_iv_success_round_trip():
    r = implied_vol(
        IVRequest(market_price=4.7594, spot=42, strike=40, t=0.5, rate=0.1, option_type="call")
    )
    assert r["iv"] == __import__("pytest").approx(0.20, abs=1e-3)


def test_american_price_reports_tree_error_and_premium_check():
    # Issue #9: the American page reports a tree error estimate and says when the premium is noise.
    r = price(
        PriceRequest(
            spot=100,
            strike=100,
            t=1.0,
            rate=0.05,
            vol=0.20,
            option_type="put",
            exercise="american",
            steps=300,
        )
    )
    assert r["tree_error_estimate"] is not None
    titles = _titles(r)
    assert "Tree error" in titles or "Premium within tree error" in titles


def test_american_price_reports_steps_and_tree_error():
    # Issue #9: the step count and a rough tree error are part of the response, not only the
    # premium.
    r = price(
        PriceRequest(
            spot=50,
            strike=50,
            t=5 / 12,
            rate=0.10,
            vol=0.40,
            option_type="put",
            exercise="american",
            steps=300,
        )
    )
    assert r["tree_steps"] == 300
    assert r["tree_error_estimate"] is not None and r["tree_error_estimate"] >= 0


def test_european_price_has_no_tree_fields():
    r = price(PriceRequest(spot=42, strike=40, t=0.5, rate=0.1, vol=0.2, option_type="call"))
    assert r["tree_steps"] is None and r["tree_error_estimate"] is None


def test_american_tree_error_is_distance_to_leisen_reimer_reference():
    # Issue #9: the tree error is |CRR value - Leisen-Reimer reference at REFERENCE_TREE_STEPS|, not
    # a step-doubling
    # change. Default steps are DEFAULT_TREE_STEPS when the request omits them.
    from options_platform.domain import ExerciseStyle, OptionType
    from options_platform.pricing.binomial import (
        DEFAULT_TREE_STEPS,
        REFERENCE_TREE_STEPS,
        crr_price,
        leisen_reimer_price,
    )

    r = price(
        PriceRequest(
            spot=50,
            strike=50,
            t=5 / 12,
            rate=0.10,
            vol=0.40,
            option_type="put",
            exercise="american",
        )
    )
    assert r["tree_steps"] == DEFAULT_TREE_STEPS
    value = crr_price(
        50, 50, 5 / 12, 0.10, 0.40, OptionType.PUT, ExerciseStyle.AMERICAN, steps=DEFAULT_TREE_STEPS
    )
    reference = leisen_reimer_price(
        50,
        50,
        5 / 12,
        0.10,
        0.40,
        OptionType.PUT,
        ExerciseStyle.AMERICAN,
        steps=REFERENCE_TREE_STEPS,
    )
    assert r["price"] == __import__("pytest").approx(value, abs=1e-9)
    assert r["tree_error_estimate"] == __import__("pytest").approx(abs(value - reference), abs=1e-9)


def test_american_price_reports_smoothed_reference():
    # Issue #9: the premium is shown beside a Leisen-Reimer value, not only the CRR tree.
    r = price(
        PriceRequest(
            spot=50,
            strike=50,
            t=5 / 12,
            rate=0.10,
            vol=0.40,
            option_type="put",
            exercise="american",
            steps=300,
        )
    )
    assert r["leisen_reimer_price"] is not None
    assert "Smoothed tree check" in _titles(r)
