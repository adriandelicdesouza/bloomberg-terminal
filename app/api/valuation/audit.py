"""Audit thresholds shared by the VAL audit route and the nightly rescore job."""

from decimal import Decimal as D

AUDIT_VS_PRIOR = D("0.10")  # prior-run change flagged above 10% with no new filing
TERMINAL_SHARE_WARN = D("0.75")
