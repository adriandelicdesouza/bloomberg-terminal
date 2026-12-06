"""Schema slices market and econ (issue #71).

Creates schemas ``market`` and ``econ`` with the entities from
docs/spec/03-data-model.md.

market: prices_daily, quotes_snapshot, fx_daily, marks, yield_curves,
option_chain_snapshots, vol_surfaces, vol_surface_inputs, vol_grid_daily,
vol_metrics_daily.

econ: series, observations, pred_markets, pred_prices, fomc_probabilities.

Design notes:

- Prices, rates, values and volumes are NUMERIC.
- Every stored value carries ``source`` and ``retrieved_at``. Tables whose
  source has an as-of date or a vintage also carry ``as_of`` or ``vintage``.
- Natural keys are unique so that job reruns upsert rather than duplicate
  (docs/spec/05-data-sources-and-jobs.md, idempotency keys).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MARKET = "market"
ECON = "econ"
REF = "ref"

MARK_METHODS = ("quote", "model_bsm", "model_crr", "model_bond", "manual")
VOL_MODELS = ("svi", "ssvi", "raw_interp")
DELTA_BUCKETS = ("10P", "25P", "50", "25C", "10C")
PRED_VENUES = ("kalshi", "polymarket")
PRED_LINKED_CODES = ("WIRP", "ECO", "RATES", "FX", "PORT")

MARKET_TABLES_DOWN = (
    "vol_metrics_daily",
    "vol_grid_daily",
    "vol_surface_inputs",
    "vol_surfaces",
    "option_chain_snapshots",
    "yield_curves",
    "marks",
    "fx_daily",
    "quotes_snapshot",
    "prices_daily",
)
ECON_TABLES_DOWN = (
    "fomc_probabilities",
    "pred_prices",
    "pred_markets",
    "observations",
    "series",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def _identity_pk() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def _provenance(vintage_column: str | None = None) -> list[sa.Column]:
    cols = [
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    ]
    if vintage_column is not None:
        cols.append(sa.Column(vintage_column, sa.Date(), nullable=True))
    return cols


def _instrument_fk(name: str = "instrument_id") -> sa.Column:
    return sa.Column(
        name, sa.BigInteger(), sa.ForeignKey(f"{REF}.instruments.id"), nullable=False
    )


def _currency_fk(name: str = "currency") -> sa.Column:
    return sa.Column(
        name, sa.CHAR(3), sa.ForeignKey(f"{REF}.currencies.code"), nullable=False
    )


def _currency_code_fk(name: str) -> sa.Column:
    return sa.Column(
        name, sa.CHAR(3), sa.ForeignKey(f"{REF}.currencies.code"), nullable=False
    )


def _bigint_fk(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.BigInteger(), sa.ForeignKey(target), nullable=False)


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {MARKET}")
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {ECON}")

    # ---------------------------------------------------------------- market
    op.create_table(
        "prices_daily",
        _identity_pk(),
        _instrument_fk(),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("open", sa.Numeric(20, 8), nullable=True),
        sa.Column("high", sa.Numeric(20, 8), nullable=True),
        sa.Column("low", sa.Numeric(20, 8), nullable=True),
        sa.Column("close", sa.Numeric(20, 8), nullable=False),
        sa.Column("adj_close", sa.Numeric(20, 8), nullable=True),
        sa.Column("volume", sa.Numeric(24, 4), nullable=True),
        _currency_fk(),
        *_provenance(),
        sa.UniqueConstraint("instrument_id", "trade_date", name="uq_prices_daily_key"),
        sa.CheckConstraint("close >= 0", name="ck_prices_daily_close"),
        sa.CheckConstraint(
            "high IS NULL OR low IS NULL OR high >= low", name="ck_prices_daily_hl"
        ),
        sa.CheckConstraint("volume IS NULL OR volume >= 0", name="ck_prices_daily_vol"),
        schema=MARKET,
    )

    op.create_table(
        "quotes_snapshot",
        _identity_pk(),
        _instrument_fk(),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bid", sa.Numeric(20, 8), nullable=True),
        sa.Column("ask", sa.Numeric(20, 8), nullable=True),
        sa.Column("last", sa.Numeric(20, 8), nullable=True),
        sa.Column("bid_size", sa.Numeric(24, 4), nullable=True),
        sa.Column("ask_size", sa.Numeric(24, 4), nullable=True),
        sa.Column("venue", sa.Text(), nullable=True),
        _currency_fk(),
        *_provenance(),
        sa.UniqueConstraint(
            "instrument_id", "ts", "source", name="uq_quotes_snapshot_key"
        ),
        sa.CheckConstraint(
            "(bid IS NULL OR bid >= 0) AND (ask IS NULL OR ask >= 0)",
            name="ck_quotes_snapshot_nonneg",
        ),
        schema=MARKET,
    )

    op.create_table(
        "fx_daily",
        _identity_pk(),
        _currency_code_fk("base"),
        _currency_code_fk("quote"),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(20, 10), nullable=False),
        *_provenance(),
        sa.UniqueConstraint("base", "quote", "rate_date", name="uq_fx_daily_key"),
        sa.CheckConstraint("rate > 0", name="ck_fx_daily_rate"),
        sa.CheckConstraint("base <> quote", name="ck_fx_daily_distinct"),
        schema=MARKET,
    )

    op.create_table(
        "marks",
        _identity_pk(),
        _instrument_fk(),
        sa.Column("mark_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(20, 8), nullable=False),
        _currency_fk(),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("quote_acceptance", sa.Text(), nullable=True),
        sa.Column("model_inputs_hash", sa.Text(), nullable=True),
        # Who entered a manual mark (source = 'manual'); retrieved_at is when.
        sa.Column("recorded_by", sa.Text(), nullable=True),
        *_provenance(),
        sa.UniqueConstraint(
            "instrument_id", "mark_date", "method", name="uq_marks_key"
        ),
        sa.CheckConstraint(_in("method", MARK_METHODS), name="ck_marks_method"),
        sa.CheckConstraint("value >= 0", name="ck_marks_value"),
        schema=MARKET,
    )

    op.create_table(
        "yield_curves",
        _identity_pk(),
        sa.Column("curve_id", sa.Text(), nullable=False),
        sa.Column("curve_date", sa.Date(), nullable=False),
        sa.Column("tenor_months", sa.Integer(), nullable=False),
        sa.Column("rate", sa.Numeric(12, 8), nullable=False),
        *_provenance(vintage_column="vintage"),
        sa.UniqueConstraint(
            "curve_id", "curve_date", "tenor_months", name="uq_yield_curves_key"
        ),
        sa.CheckConstraint("tenor_months > 0", name="ck_yield_curves_tenor"),
        schema=MARKET,
    )

    op.create_table(
        "option_chain_snapshots",
        _identity_pk(),
        _bigint_fk("underlying_id", f"{REF}.instruments.id"),
        sa.Column("snapshot_ts", sa.DateTime(timezone=True), nullable=False),
        _bigint_fk("contract_id", f"{REF}.option_contracts.instrument_id"),
        sa.Column("bid", sa.Numeric(20, 8), nullable=True),
        sa.Column("ask", sa.Numeric(20, 8), nullable=True),
        sa.Column("last", sa.Numeric(20, 8), nullable=True),
        sa.Column("volume", sa.Numeric(24, 4), nullable=True),
        sa.Column("open_interest", sa.Numeric(24, 4), nullable=True),
        # Implied volatility as reported by the vendor, not our fit.
        sa.Column("iv_vendor", sa.Numeric(12, 8), nullable=True),
        sa.Column("last_trade_time", sa.DateTime(timezone=True), nullable=True),
        _currency_fk(),
        *_provenance(),
        sa.UniqueConstraint(
            "underlying_id", "snapshot_ts", "contract_id", name="uq_option_chain_key"
        ),
        schema=MARKET,
    )

    op.create_table(
        "vol_surfaces",
        _identity_pk(),
        _bigint_fk("underlying_id", f"{REF}.instruments.id"),
        sa.Column("as_of_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("params", postgresql.JSONB(), nullable=False),
        sa.Column("arbitrage_checks", postgresql.JSONB(), nullable=True),
        sa.Column("inputs_hash", sa.Text(), nullable=False),
        *_provenance(),
        sa.UniqueConstraint(
            "underlying_id", "as_of_ts", "model", name="uq_vol_surfaces_key"
        ),
        sa.CheckConstraint(_in("model", VOL_MODELS), name="ck_vol_surfaces_model"),
        schema=MARKET,
    )

    op.create_table(
        "vol_surface_inputs",
        _identity_pk(),
        _bigint_fk("surface_id", f"{MARKET}.vol_surfaces.id"),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("forward", sa.Numeric(20, 8), nullable=False),
        sa.Column("strikes", postgresql.ARRAY(sa.Numeric(20, 8)), nullable=False),
        sa.Column("parity_residual", sa.Numeric(20, 8), nullable=True),
        sa.Column("rate_curve_date", sa.Date(), nullable=True),
        sa.Column("rate", sa.Numeric(12, 8), nullable=True),
        sa.Column("dividend_schedule", postgresql.JSONB(), nullable=True),
        sa.Column("implied_dividend", sa.Numeric(12, 8), nullable=True),
        sa.Column("borrow", sa.Numeric(12, 8), nullable=True),
        *_provenance(),
        sa.UniqueConstraint("surface_id", "expiry", name="uq_vol_surface_inputs_key"),
        schema=MARKET,
    )

    op.create_table(
        "vol_grid_daily",
        _identity_pk(),
        _bigint_fk("underlying_id", f"{REF}.instruments.id"),
        sa.Column("grid_date", sa.Date(), nullable=False),
        sa.Column("tenor", sa.Text(), nullable=False),
        sa.Column("delta_bucket", sa.Text(), nullable=False),
        sa.Column("iv", sa.Numeric(12, 8), nullable=False),
        *_provenance(),
        sa.UniqueConstraint(
            "underlying_id",
            "grid_date",
            "tenor",
            "delta_bucket",
            name="uq_vol_grid_daily_key",
        ),
        sa.CheckConstraint(
            _in("delta_bucket", DELTA_BUCKETS), name="ck_vol_grid_daily_bucket"
        ),
        sa.CheckConstraint("iv >= 0", name="ck_vol_grid_daily_iv"),
        schema=MARKET,
    )

    op.create_table(
        "vol_metrics_daily",
        _identity_pk(),
        _bigint_fk("underlying_id", f"{REF}.instruments.id"),
        sa.Column("metrics_date", sa.Date(), nullable=False),
        # Metrics stay null while their rolling window is still warming up.
        sa.Column("iv30", sa.Numeric(12, 8), nullable=True),
        sa.Column("iv90", sa.Numeric(12, 8), nullable=True),
        sa.Column("hv20", sa.Numeric(12, 8), nullable=True),
        sa.Column("iv_rank", sa.Numeric(12, 8), nullable=True),
        sa.Column("iv_percentile", sa.Numeric(12, 8), nullable=True),
        sa.Column("rr25", sa.Numeric(12, 8), nullable=True),
        sa.Column("fly25", sa.Numeric(12, 8), nullable=True),
        sa.Column("term_ratio", sa.Numeric(12, 8), nullable=True),
        sa.Column("expected_move", postgresql.JSONB(), nullable=True),
        *_provenance(),
        sa.UniqueConstraint(
            "underlying_id", "metrics_date", name="uq_vol_metrics_daily_key"
        ),
        schema=MARKET,
    )

    # ------------------------------------------------------------------ econ
    op.create_table(
        "series",
        sa.Column("id", sa.Text(), primary_key=True),  # e.g. FRED:DGS10
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("frequency", sa.Text(), nullable=False),
        sa.Column("units", sa.Text(), nullable=False),
        sa.Column("seasonal_adjustment", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_provenance(),
        schema=ECON,
    )

    op.create_table(
        "observations",
        _identity_pk(),
        sa.Column(
            "series_id", sa.Text(), sa.ForeignKey(f"{ECON}.series.id"), nullable=False
        ),
        sa.Column("obs_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(24, 8), nullable=True),
        # Realtime start of this vintage of the observation.
        sa.Column("vintage", sa.Date(), nullable=False),
        *_provenance(),
        sa.UniqueConstraint(
            "series_id", "obs_date", "vintage", name="uq_observations_key"
        ),
        schema=ECON,
    )

    op.create_table(
        "pred_markets",
        _identity_pk(),
        sa.Column("venue", sa.Text(), nullable=False),
        sa.Column("market_id", sa.Text(), nullable=False),
        sa.Column("event", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("linked_code", sa.Text(), nullable=True),
        *_provenance(),
        sa.UniqueConstraint("venue", "market_id", name="uq_pred_markets_key"),
        sa.CheckConstraint(_in("venue", PRED_VENUES), name="ck_pred_markets_venue"),
        sa.CheckConstraint(
            f"linked_code IS NULL OR {_in('linked_code', PRED_LINKED_CODES)}",
            name="ck_pred_markets_linked_code",
        ),
        schema=ECON,
    )

    op.create_table(
        "pred_prices",
        _identity_pk(),
        _bigint_fk("market_id", f"{ECON}.pred_markets.id"),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("yes_price", sa.Numeric(10, 6), nullable=True),
        sa.Column("volume", sa.Numeric(24, 4), nullable=True),
        sa.Column("open_interest", sa.Numeric(24, 4), nullable=True),
        *_provenance(),
        sa.UniqueConstraint("market_id", "ts", name="uq_pred_prices_key"),
        sa.CheckConstraint(
            "yes_price IS NULL OR (yes_price >= 0 AND yes_price <= 1)",
            name="ck_pred_prices_yes",
        ),
        schema=ECON,
    )

    op.create_table(
        "fomc_probabilities",
        _identity_pk(),
        sa.Column("meeting_date", sa.Date(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("p_cut", sa.Numeric(10, 6), nullable=True),
        sa.Column("p_hold", sa.Numeric(10, 6), nullable=True),
        sa.Column("p_hike", sa.Numeric(10, 6), nullable=True),
        sa.Column("implied_rate", sa.Numeric(10, 6), nullable=True),
        *_provenance(),
        sa.UniqueConstraint(
            "meeting_date", "source", "ts", name="uq_fomc_probabilities_key"
        ),
        sa.CheckConstraint(
            "(p_cut IS NULL OR p_cut BETWEEN 0 AND 1)"
            " AND (p_hold IS NULL OR p_hold BETWEEN 0 AND 1)"
            " AND (p_hike IS NULL OR p_hike BETWEEN 0 AND 1)",
            name="ck_fomc_probabilities_range",
        ),
        schema=ECON,
    )


def downgrade() -> None:
    for table in ECON_TABLES_DOWN:
        op.drop_table(table, schema=ECON)
    for table in MARKET_TABLES_DOWN:
        op.drop_table(table, schema=MARKET)
    op.execute(f"DROP SCHEMA IF EXISTS {ECON}")
    op.execute(f"DROP SCHEMA IF EXISTS {MARKET}")
