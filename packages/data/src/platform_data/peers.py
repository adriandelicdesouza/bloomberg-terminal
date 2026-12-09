"""SIC peer sets for the valuation hover histograms (spec 12, decision: SIC by default).

Pure functions over data the caller already holds: no HTTP, no database. The SIC
code comes from the stored SEC submissions (``Submission.sic``). A hand-kept list,
when given, replaces the SIC group, as the decision in spec 12 says.

Rules:
* The subject company is never its own peer.
* Only companies with a SIC code are candidates. Companies without one are left out.
* At most ``cap`` peers are kept (default 50), taken in ascending instrument id so the
  result is deterministic.
* Fewer than ``MIN_PEERS`` (5) peers gives ``too_few=True``. The page then shows
  "Too few peers" and does not draw a histogram.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

MIN_PEERS = 5
DEFAULT_CAP = 50


@dataclass(frozen=True)
class PeerSet:
    subject: int
    source: str  # "sic" or "hand"
    sic: str | None  # the SIC group used, when source is "sic"
    peers: tuple[int, ...]
    cap_applied: bool

    @property
    def too_few(self) -> bool:
        return len(self.peers) < MIN_PEERS


def peers_by_sic(
    subject: int,
    sic_by_instrument: Mapping[int, str | None],
    *,
    cap: int = DEFAULT_CAP,
) -> PeerSet:
    """Peers in the subject's SIC group. Empty when the subject has no SIC code."""
    if cap < 1:
        raise ValueError("cap must be at least 1")
    sic = sic_by_instrument.get(subject)
    if not sic:
        return PeerSet(
            subject=subject, source="sic", sic=None, peers=(), cap_applied=False
        )
    members = sorted(
        i for i, code in sic_by_instrument.items() if code == sic and i != subject
    )
    kept = tuple(members[:cap])
    return PeerSet(
        subject=subject,
        source="sic",
        sic=sic,
        peers=kept,
        cap_applied=len(members) > cap,
    )


def peers_from_hand_list(
    subject: int,
    hand_list: Iterable[int],
    *,
    cap: int = DEFAULT_CAP,
) -> PeerSet:
    """A hand-kept peer list overrides the SIC group.

    The subject is removed if it is listed.
    """
    if cap < 1:
        raise ValueError("cap must be at least 1")
    unique = sorted({i for i in hand_list if i != subject})
    return PeerSet(
        subject=subject,
        source="hand",
        sic=None,
        peers=tuple(unique[:cap]),
        cap_applied=len(unique) > cap,
    )


def resolve_peers(
    subject: int,
    sic_by_instrument: Mapping[int, str | None],
    hand_list: Iterable[int] | None = None,
    *,
    cap: int = DEFAULT_CAP,
) -> PeerSet:
    """Hand list when given, otherwise the SIC group.

    This is the function callers use.
    """
    if hand_list is not None:
        return peers_from_hand_list(subject, hand_list, cap=cap)
    return peers_by_sic(subject, sic_by_instrument, cap=cap)
