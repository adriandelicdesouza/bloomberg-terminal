"""On-demand market snapshot for one ticker. Light by design: one ticker, one expiry, cached on disk.

Providers are pluggable. YFinanceAdapter is the first one; a Bloomberg adapter can implement the same class later.
"""

from __future__ import annotations

import json
import math
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from options_platform.data.quotes import two_sided_mid
from options_platform.domain import OptionType

TRADING_DAYS = 252
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[3] / "data" / "cache"


@dataclass(frozen=True)
class OptionRow:
    strike: float
    option_type: OptionType
    bid: float | None
    ask: float | None
    last: float | None
    market_iv: float | None

    @property
    def mid(self) -> float | None:
        """Two-sided, uncrossed mid, or None. The last trade is never used as a mid (#4)."""
        return two_sided_mid(self.bid, self.ask)[0]

    @property
    def quote_issue(self) -> str | None:
        """Why this row has no usable mid, or None when it has one."""
        return two_sided_mid(self.bid, self.ask)[1]

    @property
    def last_trade(self) -> float | None:
        """The last traded price, for reference only. It is not a price for the option today."""
        return self.last


@dataclass(frozen=True)
class Snapshot:
    ticker: str
    fetched_at: float
    spot: float | None
    risk_free_rate: float | None
    realized_vol: float | None
    expiry: date | None
    rows: tuple[OptionRow, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)
    # Continuous dividend yield q as a decimal, with where it came from (#14). None means unknown.
    dividend_yield: float | None = None
    dividend_source: str | None = None


class MarketDataProvider(ABC):
    @abstractmethod
    def fetch(self, ticker: str, expiry: date | None = None) -> Snapshot: ...


def realized_vol(closes: list[float]) -> float | None:
    """Annualised stdev of daily log returns. None if fewer than 2 returns."""
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False) if a > 0 and b > 0]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(TRADING_DAYS)


def trailing_dividend_yield(dividends: list[tuple[date, float]], spot: float | None, as_of: date) -> float | None:
    """Continuous-yield proxy: cash dividends paid in the 365 days to as_of, divided by spot.

    Returns None when the dividend history or spot is unknown. A stock with no dividend in the window
    returns 0.0, which is a real value and not a missing one.
    """
    if spot is None or spot <= 0:
        return None
    start = date.fromordinal(as_of.toordinal() - 365)
    total = sum(amount for when, amount in dividends if start < when <= as_of and amount > 0)
    return total / spot


def rate_from_irx_percent(quote: float | None) -> float | None:
    """^IRX is quoted in percent (e.g. 4.5 means 4.5%). Return decimal."""
    if quote is None or quote <= 0:
        return None
    return quote / 100.0


class YFinanceAdapter(MarketDataProvider):
    def __init__(self, cache_dir: Path = DEFAULT_CACHE_DIR, ttl_seconds: int = 900, vol_window: int = 30):
        self.cache_dir = cache_dir
        self.ttl = ttl_seconds
        self.vol_window = vol_window

    def fetch(self, ticker: str, expiry: date | None = None) -> Snapshot:
        key = f"{ticker.upper()}_{expiry.isoformat() if expiry else 'nearest'}"
        cached = self._read_cache(key)
        if cached is not None:
            return cached
        snap = self._fetch_live(ticker, expiry)
        self._write_cache(key, snap)
        return snap

    # --- live fetch (imported lazily so tests run offline) ---
    def _fetch_live(self, ticker: str, expiry: date | None) -> Snapshot:
        import yfinance as yf

        notes: list[str] = []
        tk = yf.Ticker(ticker.upper())

        spot = None
        try:
            hist = tk.history(period="1y", interval="1d", auto_adjust=False)
            closes = [float(x) for x in hist["Close"].dropna().tolist()]
            if closes:
                spot = closes[-1]
            vol = realized_vol(closes[-(self.vol_window + 1):])
            if vol is None:
                notes.append("not enough price history for realized vol")
        except Exception as exc:  # network or symbol errors
            vol = None
            notes.append(f"price history failed: {exc}")

        rate = None
        try:
            irx = yf.Ticker("^IRX").history(period="5d", interval="1d")
            last = float(irx["Close"].dropna().iloc[-1])
            rate = rate_from_irx_percent(last)
        except Exception as exc:
            notes.append(f"rate fetch failed: {exc}")

        dividend_yield, dividend_source = None, None
        try:
            divs = [(idx.date(), float(v)) for idx, v in tk.dividends.items()]
            dividend_yield = trailing_dividend_yield(divs, spot, date.today())
            dividend_source = "trailing 12-month cash dividends / spot (yfinance dividend history)"
        except Exception as exc:
            notes.append(f"dividend history failed: {exc}")

        expiries = tk.options or ()
        chosen = None
        rows: list[OptionRow] = []
        if expiries:
            chosen = _pick_expiry(expiries, expiry)
            try:
                chain = tk.option_chain(chosen.isoformat())
                rows = _rows_from_chain(chain.calls, OptionType.CALL) + _rows_from_chain(chain.puts, OptionType.PUT)
            except Exception as exc:
                notes.append(f"option chain failed: {exc}")
        else:
            notes.append("no listed expiries returned")

        return Snapshot(
            ticker=ticker.upper(),
            fetched_at=time.time(),
            spot=spot,
            risk_free_rate=rate,
            realized_vol=vol,
            expiry=chosen,
            rows=tuple(rows),
            notes=tuple(notes),
            dividend_yield=dividend_yield,
            dividend_source=dividend_source,
        )

    # --- cache ---
    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> Snapshot | None:
        path = self._path(key)
        if not path.exists():
            return None
        data = json.loads(path.read_text())
        if time.time() - data["fetched_at"] > self.ttl:
            return None
        rows = tuple(
            OptionRow(
                strike=r["strike"],
                option_type=OptionType(r["option_type"]),
                bid=r["bid"],
                ask=r["ask"],
                last=r["last"],
                market_iv=r["market_iv"],
            )
            for r in data["rows"]
        )
        return Snapshot(
            ticker=data["ticker"],
            fetched_at=data["fetched_at"],
            spot=data["spot"],
            risk_free_rate=data["risk_free_rate"],
            realized_vol=data["realized_vol"],
            expiry=date.fromisoformat(data["expiry"]) if data["expiry"] else None,
            rows=rows,
            notes=tuple(data["notes"]),
            dividend_yield=data.get("dividend_yield"),
            dividend_source=data.get("dividend_source"),
        )

    def _write_cache(self, key: str, snap: Snapshot) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        payload = asdict(snap)
        payload["expiry"] = snap.expiry.isoformat() if snap.expiry else None
        payload["rows"] = [{**asdict(r), "option_type": r.option_type.value} for r in snap.rows]
        payload["notes"] = list(snap.notes)
        self._path(key).write_text(json.dumps(payload, indent=2))


def _pick_expiry(listed: tuple[str, ...], wanted: date | None) -> date:
    dates = sorted(date.fromisoformat(e) for e in listed)
    if wanted is None:
        today = date.today()
        future = [d for d in dates if d >= today]
        return future[0] if future else dates[-1]
    return min(dates, key=lambda d: abs((d - wanted).days))


def _rows_from_chain(df, option_type: OptionType) -> list[OptionRow]:
    out: list[OptionRow] = []
    for _, r in df.iterrows():
        out.append(
            OptionRow(
                strike=float(r["strike"]),
                option_type=option_type,
                bid=_num(r.get("bid")),
                ask=_num(r.get("ask")),
                last=_num(r.get("lastPrice")),
                market_iv=_num(r.get("impliedVolatility")),
            )
        )
    return out


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v