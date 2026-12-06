"""Rules, events and outbound rows (docs/spec/03-data-model.md, ``notify``).

Outbound delivery ships disabled: with ``NOTIFY_OUTBOUND_ENABLED`` unset or ``0``,
``record_event`` writes one ``suppressed`` outbound row per configured channel and no
channel object is ever asked to send, so no email or push code path runs. Channels
are injected; this module defines none with credentials.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

FLAG = "NOTIFY_OUTBOUND_ENABLED"
SEVERITIES = ("info", "warning", "critical")
RULE_KINDS = ("threshold", "tp_sl", "holding")


def outbound_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only when the flag is exactly ``1``. Anything else (unset, ``0``) is off."""
    return (os.environ if env is None else env).get(FLAG, "0").strip() == "1"


class Channel(Protocol):
    name: str

    def send(self, subject: str, body: str) -> None:
        """Deliver one message; raise on failure."""
        ...


@dataclass(frozen=True)
class Event:
    rule_id: int | None
    severity: str
    payload: Mapping[str, Any]

    def subject(self) -> str:
        return str(self.payload.get("title") or f"{self.severity} alert")

    def body(self) -> str:
        return str(
            self.payload.get("text") or json.dumps(dict(self.payload), default=str)
        )


def create_rule(conn: Any, kind: str, target: str, condition: Mapping[str, Any]) -> int:
    if kind not in RULE_KINDS:
        raise ValueError(f"unknown rule kind {kind!r}")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO notify.rules (kind, target, condition) "
            "VALUES (%s, %s, %s::jsonb) RETURNING id",
            (kind, target, json.dumps(dict(condition), default=str)),
        )
        return int(cur.fetchone()[0])


def record_event(
    conn: Any,
    event: Event,
    channels: Sequence[Channel] = (),
    env: Mapping[str, str] | None = None,
) -> dict[str, int]:
    """Store the event and one outbound row per channel. Returns counts by status."""
    if event.severity not in SEVERITIES:
        raise ValueError(f"unknown severity {event.severity!r}")
    enabled = outbound_enabled(env)
    counts = {"suppressed": 0, "sent": 0, "failed": 0}
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO notify.events (rule_id, payload, severity) "
            "VALUES (%s, %s::jsonb, %s) RETURNING id",
            (
                event.rule_id,
                json.dumps(dict(event.payload), default=str),
                event.severity,
            ),
        )
        event_id = int(cur.fetchone()[0])
        for channel in channels:
            status, error = "suppressed", None
            if enabled:
                try:
                    channel.send(event.subject(), event.body())
                    status = "sent"
                except Exception as exc:  # a failed channel never blocks the others
                    status, error = "failed", f"{type(exc).__name__}: {exc}"[:500]
            cur.execute(
                "INSERT INTO notify.outbound "
                "(event_id, channel, status, attempted_at, error) "
                "VALUES (%s, %s, %s, CASE WHEN %s THEN now() END, %s)",
                (event_id, channel.name, status, status != "suppressed", error),
            )
            counts[status] += 1
    return counts
