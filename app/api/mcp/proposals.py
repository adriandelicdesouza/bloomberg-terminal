"""MCP proposal tools (#154; docs/spec/07-ai-framework.md).

Proposal tools write strictly to ``ai.drafts`` with ``status="draft"``.
They never book trades, modify orders, or edit the watchlist (D22).
Inputs are validated with the same Pydantic models as the API routers.
"""

from __future__ import annotations

import datetime as dt
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from app.api.db.models_ops import Draft
from app.api.deps import DecimalStr, database_url, make_session_factory
from app.api.mcp.server import Fetcher, scrub
from app.api.routers.trades import TradeIn
from app.api.routers.wl import WatchIn

_PROVIDERS = ("claude_cli", "api")
_DEFAULT_MODEL = "claude-haiku-5-5"
_DEFAULT_PROVIDER = "claude_cli"


class NarrativeDraftIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)


class OrderLevelProposalIn(BaseModel):
    order_id: int = Field(gt=0)
    take_profit: DecimalStr | None = None
    stop_loss: DecimalStr | None = None

    @model_validator(mode="after")
    def _check_levels(self) -> OrderLevelProposalIn:
        if self.take_profit is None and self.stop_loss is None:
            raise ValueError("at least one of take_profit or stop_loss is required")
        for val in (self.take_profit, self.stop_loss):
            if val is not None and Decimal(val) <= 0:
                raise ValueError("take_profit and stop_loss must be positive")
        return self


def _open_session(asgi_app: Any):
    state = getattr(asgi_app, "state", None)
    factory = getattr(state, "session_factory", None)
    if factory is None:
        factory = make_session_factory(database_url())
        if state is not None:
            state.session_factory = factory
    return factory()


def _draft_envelope(data: Any, status: str = "ok", reason: str | None = None) -> dict:
    out: dict[str, Any] = {
        "status": status,
        "source": "ai.drafts",
        "retrieved_at": datetime.now(UTC).isoformat(),
        "data": scrub(data),
    }
    if reason:
        out["reason"] = reason
    return out


def _error(reason: str) -> dict:
    return _draft_envelope(None, status="error", reason=reason)


def _unavailable(reason: str) -> dict:
    return _draft_envelope(None, status="unavailable", reason=reason)


def _write_draft(
    asgi_app: Any,
    *,
    kind: str,
    subject: str,
    body: str,
    proposal: dict[str, Any] | None,
    tool_refs: list[dict[str, Any]] | None,
    model: str,
    provider: str,
) -> dict:
    if provider not in _PROVIDERS:
        return _error(f"unsupported provider: {provider!r}")
    draft = Draft(
        kind=kind,
        subject=subject,
        body=body,
        proposal=scrub(proposal) if proposal is not None else None,
        model=model,
        provider=provider,
        tool_calls=scrub(tool_refs or []),
        status="draft",
    )
    with _open_session(asgi_app) as session:
        session.add(draft)
        session.commit()
        session.refresh(draft)
    return _draft_envelope(
        {
            "draft_id": draft.id,
            "kind": draft.kind,
            "subject": draft.subject,
            "status": draft.status,
        }
    )


async def _resolve_instrument(
    fetcher: Fetcher, instrument: str | int
) -> tuple[int | None, str]:
    if isinstance(instrument, int) and not isinstance(instrument, bool):
        return instrument, str(instrument)
    raw = str(instrument).strip()
    if raw.isdigit():
        return int(raw), raw
    iid = await fetcher.instrument_id(raw)
    return iid, raw


def register_proposal_tools(mcp: Any, fetcher: Fetcher, asgi_app: Any) -> None:
    """Register the four draft-only proposal tools on ``mcp``."""

    @mcp.tool()
    async def draft_narrative(
        subject: str,
        body: str,
        tool_refs: list[dict[str, Any]] | None = None,
        model: str = _DEFAULT_MODEL,
        provider: str = _DEFAULT_PROVIDER,
    ) -> dict:
        """Write a narrative draft for a ticker, the portfolio, or the digest."""
        try:
            validated = NarrativeDraftIn(subject=subject.strip(), body=body)
        except ValidationError as exc:
            return _error(str(exc))
        return _write_draft(
            asgi_app,
            kind="narrative",
            subject=validated.subject,
            body=validated.body,
            proposal=None,
            tool_refs=tool_refs,
            model=model,
            provider=provider,
        )

    @mcp.tool()
    async def propose_trade(
        instrument: str | int,
        side: Literal["buy", "sell", "sell_short", "buy_to_cover"],
        qty: str,
        rationale: str,
        price: str = "0",
        account: str = "MAIN",
        currency: str = "USD",
        trade_date: str | None = None,
        fees: str | None = None,
        note: str | None = None,
        tool_refs: list[dict[str, Any]] | None = None,
        model: str = _DEFAULT_MODEL,
        provider: str = _DEFAULT_PROVIDER,
    ) -> dict:
        """Propose a trade draft in ai.drafts. Never books a trade or order."""
        if not rationale.strip():
            return _error("rationale is required")
        iid, subject = await _resolve_instrument(fetcher, instrument)
        if iid is None:
            return _unavailable(f"no instrument for {instrument}")
        try:
            trade_in = TradeIn(
                account=account,
                instrument_id=iid,
                side=side,
                quantity=qty,
                price=price,
                fees=fees,
                currency=currency,
                trade_date=trade_date or dt.date.today().isoformat(),  # type: ignore[arg-type]
                note=note,
            )
        except ValidationError as exc:
            return _error(str(exc))
        return _write_draft(
            asgi_app,
            kind="trade_proposal",
            subject=subject,
            body=rationale,
            proposal={
                "trade": trade_in.model_dump(mode="json"),
                "rationale": rationale,
            },
            tool_refs=tool_refs,
            model=model,
            provider=provider,
        )

    @mcp.tool()
    async def propose_order_levels(
        position: int | str,
        tp: str | None = None,
        sl: str | None = None,
        rationale: str = "",
        tool_refs: list[dict[str, Any]] | None = None,
        model: str = _DEFAULT_MODEL,
        provider: str = _DEFAULT_PROVIDER,
    ) -> dict:
        """Propose paper TP/SL order levels in ai.drafts. Never modifies pf.orders."""
        if not rationale.strip():
            return _error("rationale is required")
        try:
            order_id = int(position)
        except (TypeError, ValueError):
            return _error(f"invalid order/position id: {position!r}")
        try:
            levels = OrderLevelProposalIn(
                order_id=order_id, take_profit=tp, stop_loss=sl
            )
        except ValidationError as exc:
            return _error(str(exc))
        proposal = levels.model_dump(mode="json", exclude_none=True)
        proposal["rationale"] = rationale
        return _write_draft(
            asgi_app,
            kind="order_level_change",
            subject=f"order:{levels.order_id}",
            body=rationale,
            proposal=proposal,
            tool_refs=tool_refs,
            model=model,
            provider=provider,
        )

    @mcp.tool()
    async def propose_watchlist_change(
        action: Literal["add", "remove"],
        instrument: str | int,
        rationale: str,
        note: str | None = None,
        tags: list[str] | None = None,
        tool_refs: list[dict[str, Any]] | None = None,
        model: str = _DEFAULT_MODEL,
        provider: str = _DEFAULT_PROVIDER,
    ) -> dict:
        """Propose a watchlist add/remove draft in ai.drafts (no pf.watchlist write)."""
        if not rationale.strip():
            return _error("rationale is required")
        if action not in ("add", "remove"):
            return _error(f"action must be 'add' or 'remove', got {action!r}")
        iid, subject = await _resolve_instrument(fetcher, instrument)
        if iid is None:
            return _unavailable(f"no instrument for {instrument}")
        try:
            watch_in = WatchIn(instrument_id=iid, note=note, tags=tags or [])
        except ValidationError as exc:
            return _error(str(exc))
        return _write_draft(
            asgi_app,
            kind="watchlist_change",
            subject=subject,
            body=rationale,
            proposal={
                "instrument_id": watch_in.instrument_id,
                "action": action,
                "note": watch_in.note,
                "tags": watch_in.tags,
                "rationale": rationale,
            },
            tool_refs=tool_refs,
            model=model,
            provider=provider,
        )
