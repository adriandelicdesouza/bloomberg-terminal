"""Synthetic chains for the surface tests (#106-#109). Generated from known SVI parameters, so
the fits can be checked against the truth. No network."""

from __future__ import annotations

import math

from scipy.stats import norm

from options_platform.surface.svi import SVIParams

SPOT = 100.0
RATE = 0.04
LOG_MONEYNESS = [-0.40 + 0.04 * i for i in range(21)]  # -0.40 .. 0.40

# Known truth: one slice per expiry, arbitrage-free by construction (small b, sigma).
T_1M = 30 / 365
T_3M = 91 / 365
T_1Y = 1.0
TRUE_SLICES = {
    T_1M: SVIParams(a=0.001, b=0.06, rho=-0.30, m=0.00, sigma=0.15),
    T_3M: SVIParams(a=0.004, b=0.06, rho=-0.30, m=0.00, sigma=0.15),
    T_1Y: SVIParams(a=0.020, b=0.08, rho=-0.35, m=0.02, sigma=0.20),
}


def forward_for(t: float, rate: float = RATE, div_yield: float = 0.01) -> float:
    return SPOT * math.exp((rate - div_yield) * t)


def ivs_from_params(params: SVIParams, t: float, forward: float, log_m=LOG_MONEYNESS):
    strikes = [forward * math.exp(k) for k in log_m]
    ivs = [math.sqrt(float(params.total_variance(k)) / t) for k in log_m]
    return tuple(strikes), tuple(ivs)


def black_call_put(forward: float, strike: float, t: float, vol: float, rate: float = RATE):
    """Call and put on the forward (Black 76), so that C - P = DF * (F - K) exactly."""
    df = math.exp(-rate * t)
    d1 = (math.log(forward / strike) + 0.5 * vol * vol * t) / (vol * math.sqrt(t))
    d2 = d1 - vol * math.sqrt(t)
    call = df * (forward * norm.cdf(d1) - strike * norm.cdf(d2))
    put = df * (strike * norm.cdf(-d2) - forward * norm.cdf(-d1))
    return call, put


def parity_pairs(forward: float, t: float, vol: float = 0.25, rate: float = RATE):
    """(strike, call, put) for strikes around the forward."""
    strikes = [forward * math.exp(k) for k in (-0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.20)]
    return [(K, *black_call_put(forward, K, t, vol, rate)) for K in strikes]
