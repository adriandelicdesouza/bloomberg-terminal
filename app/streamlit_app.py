"""Streamlit front end. Thin layer: all maths lives in options_platform.pricing and data."""

from __future__ import annotations

from datetime import date

import plotly.graph_objects as go
import streamlit as st

from options_platform.data.market_data import YFinanceAdapter
from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_greeks, bsm_price
from options_platform.pricing.greeks import fd_greeks
from options_platform.pricing.implied_vol import solve_implied_vol
from options_platform.pricing.signals import mispricing
from options_platform.pricing.smile import smile

st.set_page_config(page_title="Options pricing PoC", layout="wide")
st.title("Options pricing PoC")

# ---------- sidebar: fetch on demand ----------
with st.sidebar:
    st.header("1. Fetch one ticker")
    ticker = st.text_input("Ticker", value="AAPL").strip().upper()
    if st.button("Fetch market data", type="primary"):
        with st.spinner("Fetching..."):
            st.session_state["snap"] = YFinanceAdapter().fetch(ticker)
    snap = st.session_state.get("snap")
    if snap and snap.ticker == ticker:
        st.caption(f"Snapshot {snap.ticker}, expiry {snap.expiry}, {len(snap.rows)} option rows")
        for note in snap.notes:
            st.warning(note)
    else:
        snap = None
        st.info("Fetch a ticker, or type inputs by hand.")

# ---------- inputs (prefilled from snapshot, overridable) ----------
st.header("2. Inputs")
c1, c2, c3, c4 = st.columns(4)
spot = c1.number_input("Spot", value=float(snap.spot) if snap and snap.spot else 100.0, min_value=0.01)
rate = c2.number_input("Risk-free rate (decimal)", value=float(snap.risk_free_rate) if snap and snap.risk_free_rate else 0.04, format="%.4f")
vol = c3.number_input("Volatility (decimal)", value=float(snap.realized_vol) if snap and snap.realized_vol else 0.25, min_value=0.0001, format="%.4f")
q = c4.number_input("Dividend yield q (decimal)", value=0.0, min_value=0.0, format="%.4f")

d1, d2, d3, d4 = st.columns(4)
default_expiry = snap.expiry if snap and snap.expiry else date.today().replace(year=date.today().year + 1)
expiry = d1.date_input("Expiry", value=default_expiry, min_value=date.today())
strike = d2.number_input("Strike", value=float(round(spot)), min_value=0.01)
option_type = OptionType(d3.selectbox("Type", ["call", "put"]))
exercise = ExerciseStyle(d4.selectbox("Exercise", ["european", "american"]))

t = max((expiry - date.today()).days, 0) / 365.0
steps = st.slider("Binomial steps (American)", 50, 1000, 300, step=50)

if t <= 0:
    st.error("Expiry must be in the future.")
    st.stop()

# ---------- model ----------
if exercise is ExerciseStyle.EUROPEAN:
    model_price = bsm_price(spot, strike, t, rate, vol, option_type, q)
    greeks = bsm_greeks(spot, strike, t, rate, vol, option_type, q)
    model_name = "BSM (closed form)"
else:
    model_price = crr_price(spot, strike, t, rate, vol, option_type, exercise, q, steps)
    greeks = fd_greeks(
        lambda s_, t_, r_, v_: crr_price(s_, strike, t_, r_, v_, option_type, exercise, q, steps),
        spot, t, rate, vol,
    )
    model_name = f"CRR binomial, {steps} steps (finite-difference Greeks)"

# ---------- market comparison ----------
market_mid = None
market_iv = None
if snap:
    matches = [r for r in snap.rows if r.option_type is option_type and abs(r.strike - strike) < 1e-9]
    if matches:
        market_mid = matches[0].mid
        market_iv = matches[0].market_iv

solved_iv = None
if market_mid and market_mid > 0:
    try:
        solved_iv = solve_implied_vol(
            market_mid,
            lambda v: bsm_price(spot, strike, t, rate, v, option_type, q),
        )
    except ValueError:
        solved_iv = None

st.header("3. Results")
r1, r2 = st.columns(2)
with r1:
    st.subheader(model_name)
    st.metric("Model price", f"{model_price:.4f}")
    st.write(
        {
            "delta": round(greeks.delta, 4),
            "gamma": round(greeks.gamma, 6),
            "theta (per year)": round(greeks.theta, 4),
            "vega (per 1.00 vol)": round(greeks.vega, 4),
            "rho (per 1.00 rate)": round(greeks.rho, 4),
        }
    )

with r2:
    st.subheader("Model vs market")
    if market_mid:
        sig = mispricing(model_price, market_mid, vol, solved_iv or market_iv)
        st.metric("Market mid", f"{market_mid:.4f}")
        st.metric("Price gap (model - market)", f"{sig.price_gap:.4f}", f"{(sig.price_gap_pct or 0) * 100:.2f}%")
        if sig.iv_gap is not None:
            st.metric("IV gap (market - model)", f"{sig.iv_gap * 100:.2f} vol pts")
        if solved_iv:
            st.caption(f"Market-implied vol (solved): {solved_iv:.4f}")
    else:
        st.info("No market quote for this strike and type. Fetch a ticker that lists it, or type the mid price below.")
        manual = st.number_input("Manual market price (optional)", value=0.0, min_value=0.0)
        if manual > 0:
            sig = mispricing(model_price, manual, vol)
            st.metric("Price gap (model - market)", f"{sig.price_gap:.4f}", f"{(sig.price_gap_pct or 0) * 100:.2f}%")

# ---------- smile ----------
st.header("4. Single-expiry smile")
if snap and snap.rows:
    quotes = [(r.strike, r.option_type, r.mid) for r in snap.rows if r.mid]
    points = [p for p in smile(quotes, snap.spot or spot, t, rate, q) if p.implied_vol is not None]
    if points:
        fig = go.Figure()
        for typ in (OptionType.CALL, OptionType.PUT):
            pts = [p for p in points if p.option_type is typ]
            fig.add_trace(go.Scatter(x=[p.strike for p in pts], y=[p.implied_vol for p in pts], mode="markers+lines", name=typ.value))
        fig.update_layout(xaxis_title="Strike", yaxis_title="Implied vol", height=380)
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No solvable implied vols in this chain.")
else:
    st.info("Fetch a ticker to see its smile.")