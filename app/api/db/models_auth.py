"""ORM model for schema ``auth`` (write audit trail)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            "client_class IN ('lan', 'token', 'cf_access')",
            name="ck_audit_events_client",
        ),
        {"schema": "auth"},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    route: Mapped[str] = mapped_column(Text)
    client_class: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
