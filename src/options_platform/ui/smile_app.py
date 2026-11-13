"""Streamlit page for the volatility smile analysis.

Run:  PYTHONPATH=src .venv/bin/streamlit run src/options_platform/ui/smile_app.py

Input is the sample chain, an uploaded CSV, or a manual entry form for a few strikes. Units: vols
are annualised decimals (0.25 means 25%), rates and yields are decimals. Errors in the input are
shown by name; nothing is filled in.
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from options_platform.analytics.smile import (
    SmileConfig,
    SmileResult,
    analyse,
    build_chain,
    chain_from_csv,
)

SAMPLE = Path(__file__).resolve().parents[3] / "data" / "samples" / "smile_synthetic.csv"
STRIKE_COLUMNS = ["strike", "call_bid", "call_ask", "put_bid", "put_ask"]
# Issue #32: the manual form's dividend yield has no source. The value is kept (changing it would
# change the numbers), and the panel says it is assumed.
MANUAL_DIVIDEND_DEFAULT = 0.01


def density_status(result: SmileResult) -> tuple[str, list[str]]:
    """Status of the Breeden-Litzenberger density in a smile result (issue #25).

    Returns (status, reasons): "invalid" when the density has negative points (a no-arbitrage
    failure or noisy quotes; the density is then not a probability distribution), "valid" when it
    is computed and has none, and "not computed" when fewer than three call mids allowed it. The
    density integrates only over the quoted strikes, so no mass tolerance is applied to it.
    """
    if not result.density:
        return "not computed", ["fewer than three call mids, or the density is switched off"]
    negative = [strike for strike, value in result.density if value < 0]
    if negative:
        return "invalid", [
            f"{len(negative)} of {len(result.density)} density points are negative "
            f"(strikes {min(negative):g} to {max(negative):g})"
        ]
    return "valid", []


def render_density_status(result: SmileResult) -> str:
    """Show the density status in the panel and return the status it showed (issue #25)."""
    status, reasons = density_status(result)
    if status == "invalid":
        st.error(
            "Density INVALID: this is not a probability distribution. " + "; ".join(reasons) + "."
        )
    elif status == "not computed":
        st.info("Density not computed: " + "; ".join(reasons) + ".")
    else:
        st.caption(
            "Breeden-Litzenberger density: no negative points over the quoted strikes "
            "(risk-neutral; not a forecast)."
        )
    return status


def _sidebar() -> SmileConfig:
    st.sidebar.header("Quote rules")
    spread = st.sidebar.slider("Max spread, (ask - bid) / mid", 0.05, 1.0, 0.25, 0.05)
    parity = st.sidebar.slider("Parity tolerance, % of spot", 0.1, 3.0, 0.5, 0.1) / 100
    skew_m = st.sidebar.slider("Skew points, +/- log(K/F)", 0.02, 0.30, 0.10, 0.01)
    density = st.sidebar.checkbox("Breeden-Litzenberger density", value=True)
    return SmileConfig(
        max_spread_frac=spread, parity_tol_frac=parity, skew_moneyness=skew_m, density=density
    )


def _manual_chain():
    st.caption(
        "One expiry. Times are ISO, e.g. 2026-11-13T10:00 (US/Eastern if no zone). "
        "Leave a quote blank if it is missing."
    )
    with st.form("manual"):
        c1, c2, c3 = st.columns(3)
        quote_date = c1.text_input("quote_date", "2026-11-13T10:00")
        expiry = c2.text_input("expiry", "2026-12-18T16:00")
        spot = c3.number_input("spot", min_value=0.0, value=100.0, format="%.4f")
        c4, c5 = st.columns(2)
        rate = c4.number_input("risk_free_rate (decimal)", value=0.04, format="%.4f")
        div = c5.number_input(
            "dividend_yield (decimal; the default is assumed, not sourced)",
            value=MANUAL_DIVIDEND_DEFAULT,
            format="%.4f",
        )
        table = st.data_editor(
            pd.DataFrame({c: [None] * 3 for c in STRIKE_COLUMNS}).astype(float),
            num_rows="dynamic",
            width="stretch",
            key="manual_rows",
        )
        submitted = st.form_submit_button("Analyse")
    if not submitted:
        return None
    rows = [
        {k: (None if pd.isna(v) else float(v)) for k, v in row.items()}
        for row in table.to_dict("records")
    ]
    rows = [r for r in rows if r.get("strike") is not None]
    return build_chain(
        rows,
        quote_date=quote_date,
        expiry=expiry,
        spot=spot,
        risk_free_rate=rate,
        dividend_yield=div,
    )


def _chart(result: SmileResult) -> go.Figure:
    fig = go.Figure()
    for side, col in (("call", "call_iv"), ("put", "put_iv")):
        xs = [r.strike for r in result.rows if getattr(r, col) is not None]
        ys = [getattr(r, col) for r in result.rows if getattr(r, col) is not None]
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="markers+lines", name=f"{side} IV"))
    s = result.summary
    fig.add_vline(x=result.chain.spot, line_dash="dot", line_color="grey", annotation_text="spot")
    fig.add_vline(x=s.forward, line_dash="dash", line_color="grey", annotation_text="forward")
    fig.update_layout(
        xaxis_title="Strike ($)",
        yaxis_title="Implied vol (annualised decimal; 0.25 = 25%)",
        height=440,
        margin=dict(l=10, r=10, t=30, b=10),
    )
    return fig


def render_panel(result: SmileResult, q_origin: str = "", q_assumed: bool = False) -> None:
    s, c = result.summary, result.chain
    st.subheader(f"Expiry {c.expiry.strftime('%Y-%m-%d %H:%M %Z')}, T = {s.t_years:.4f} years")
    # Issue #32: say where q came from, and that an assumed q is assumed.
    st.caption(f"Dividend yield q = {c.dividend_yield:.4f} ({q_origin}).")
    if q_assumed:
        st.warning(
            f"q = {c.dividend_yield:.4f} is an assumed default, not a sourced yield. "
            "Change it in the form if the stock pays a different dividend."
        )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Forward F", f"{s.forward:.4f}")
    m2.metric("ATM vol (decimal)", "n/a" if s.atm_vol is None else f"{s.atm_vol:.4f}")
    if s.one_sd_move is not None:
        m3.metric("1-sd move ($)", f"+/- {s.one_sd_move:.2f}", f"{s.one_sd_pct:.2%} of spot")
        st.caption(
            f"One-standard-deviation range: ${s.one_sd_down:.2f} to ${s.one_sd_up:.2f} "
            f"(down ${c.spot - s.one_sd_down:.2f}, up ${s.one_sd_up - c.spot:.2f}). "
            "Risk-neutral, under the ATM vol."
        )
    else:
        m3.metric("1-sd move ($)", "n/a")
    m4.metric(
        "Skew (vol, decimal)",
        "n/a" if s.skew_vol_points is None else f"{s.skew_vol_points:+.4f}",
        help="vol at K/F = e^-m minus vol at K/F = e^+m, annualised decimal",
    )
    if s.skew_slope is not None:
        st.write(
            f"Skew slope d vol / d log(K/F) = {s.skew_slope:+.4f} "
            "(annualised decimal per unit log-moneyness)."
        )

    if result.warnings:
        st.warning(f"{len(result.warnings)} data-quality warning(s)")
        for w in result.warnings:
            st.write(f"- {w.text()}")
    else:
        st.success("No data-quality warnings.")
    render_density_status(result)

    st.plotly_chart(_chart(result), width="stretch")
    table = pd.DataFrame(
        [
            {
                "strike": r.strike,
                "call IV (decimal)": r.call_iv,
                "put IV (decimal)": r.put_iv,
                "parity gap ($)": r.parity_gap,
                "basis": r.basis,
                "usable": r.usable,
            }
            for r in result.rows
        ]
    )
    st.dataframe(table, width="stretch", hide_index=True)


def main() -> None:
    st.set_page_config(page_title="Volatility smile", layout="wide")
    st.title("Volatility smile")
    config = _sidebar()
    source = st.radio(
        "Input", ["Sample chain (synthetic)", "Upload CSV", "Manual entry"], horizontal=True
    )
    chain = None
    q_origin = ""
    q_assumed = False
    try:
        if source.startswith("Sample"):
            chain = chain_from_csv(SAMPLE)
            q_origin = "from the synthetic sample file"
        elif source == "Upload CSV":
            upload = st.file_uploader("Option chain CSV (one expiry)", type="csv")
            if upload is not None:
                chain = chain_from_csv(io.StringIO(upload.getvalue().decode("utf-8")))
                q_origin = "from the uploaded file's dividend_yield column"
        else:
            chain = _manual_chain()
            q_origin = "typed in the manual form"
            q_assumed = chain is not None and chain.dividend_yield == MANUAL_DIVIDEND_DEFAULT
    except ValueError as error:
        st.error(str(error))
        return
    if chain is None:
        st.info("Upload a CSV or submit the manual form.")
        return
    try:
        result = analyse(chain, config)
    except ValueError as error:
        st.error(str(error))
        return
    render_panel(result, q_origin, q_assumed)


if __name__ == "__main__":  # Streamlit runs the file as __main__
    main()
