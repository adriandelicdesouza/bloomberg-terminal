"""Estimand wording (roadmap item 12, issues #12 and #13).

Checks that every combined probability has a stated estimand in code and in the UI, and that
expected-move text says risk-neutral rather than outcome frequency. These tests check strings only;
no numeric output is involved.
"""

from pathlib import Path

from nd_geometry import option_combine
from options_platform import combined
from options_platform.web import app as web_app

STATIC = Path(__file__).resolve().parents[1] / "src" / "options_platform" / "web" / "static"


def _lower(s: str) -> str:
    return " ".join(s.split()).lower()


# --- docstring estimands in code ---


def test_option_combine_module_states_all_three_estimands():
    doc = _lower(option_combine.__doc__ or "")
    assert "estimands" in doc
    assert "risk-neutral" in doc
    assert "p_dcf" in doc and "subjective" in doc
    assert "no defined estimand" in doc


def test_option_density_docstring_states_risk_neutral_estimand():
    doc = _lower(option_combine.OptionDensity.__doc__ or "")
    assert "risk-neutral" in doc
    assert "not a real-world frequency" in doc


def test_combined_docstring_states_estimand_for_each_field():
    doc = _lower(option_combine.Combined.__doc__ or "")
    assert "estimands" in doc
    assert "`option`" in doc and "risk-neutral" in doc
    assert "`dcf`" in doc and "subjective" in doc
    assert "`product` and `mixture`" in doc and "no defined estimand" in doc


def test_combined_module_docstring_states_estimands():
    doc = _lower(combined.__doc__ or "")
    assert "estimands of the probabilities" in doc
    assert "risk-neutral" in doc
    assert "subjective belief" in doc
    assert "no defined estimand" in doc


def test_combined_meaning_strings_are_heuristic_not_outcome_probabilities():
    assert "heuristic" in _lower(combined.PRODUCT_MEANING)
    assert "no defined estimand" in _lower(combined.PRODUCT_MEANING)
    assert "heuristic" in _lower(combined.MIXTURE_MEANING)
    assert "no defined estimand" in _lower(combined.MIXTURE_MEANING)
    assert "not a probability of an outcome" in _lower(combined.MIXTURE_MEANING)
    assert "heuristic agreement score" in _lower(combined.PRODUCT_CAVEAT)
    assert "not as probabilities of an outcome" in _lower(combined.PRODUCT_CAVEAT)


# --- /api/price expected-move text ---


def _expected_move_text() -> str:
    req = web_app.PriceRequest(spot=42, strike=40, t=0.5, rate=0.1, vol=0.2, option_type="call")
    r = web_app.price(req)
    notes = {e["title"]: e["text"] for e in r["explanations"]}
    assert "Expected move" in notes
    return _lower(notes["Expected move"])


def test_price_expected_move_says_risk_neutral_not_frequency():
    text = _expected_move_text()
    assert "risk-neutral" in text
    assert "not a forecast of outcome frequencies" in text
    assert "real-world probability" in text
    for phrase in ("2 in 3", "outcomes land", "how often the price will land inside"):
        assert phrase not in text


# --- static pages ---


def test_index_expected_move_definition_is_risk_neutral():
    html = _lower((STATIC / "index.html").read_text(encoding="utf-8"))
    start = html.index("<dt>expected move</dt>")
    end = html.index("</dd>", start)
    definition = html[start:end]
    assert "risk-neutral" in definition
    assert "not a forecast of how often" in definition
    assert "2 in 3" not in html
    assert "outcomes land inside" not in html


def test_app_js_expected_move_line_is_risk_neutral():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "Risk-neutral expected move about" in js
    assert "Expected move about" not in js


def test_combined_page_states_estimands():
    html = _lower((STATIC / "combined.html").read_text(encoding="utf-8"))
    assert "estimands" in html
    assert "risk-neutral" in html
    assert "subjective belief" in html
    assert "no defined estimand" in html
