from platform_data.peers import (
    MIN_PEERS,
    peers_by_sic,
    peers_from_hand_list,
    resolve_peers,
)


def universe(n: int, sic: str = "3571") -> dict[int, str | None]:
    return {i: sic for i in range(1, n + 1)}


def test_peers_exclude_subject_and_sort():
    u = universe(8)
    ps = peers_by_sic(3, u)
    assert ps.peers == (1, 2, 4, 5, 6, 7, 8)
    assert ps.sic == "3571"
    assert not ps.too_few
    assert not ps.cap_applied


def test_other_sic_groups_are_excluded():
    u = {1: "3571", 2: "3571", 3: "7372", 4: "3571", 5: "3571", 6: "3571", 7: "3571"}
    ps = peers_by_sic(1, u)
    assert ps.peers == (2, 4, 5, 6, 7)


def test_too_few_peers_flagged():
    u = universe(MIN_PEERS - 1)  # subject plus three peers: four in group
    ps = peers_by_sic(1, u)
    assert len(ps.peers) == MIN_PEERS - 2
    assert ps.too_few


def test_cap_applies_deterministically():
    u = universe(60)
    ps = peers_by_sic(60, u, cap=50)
    assert len(ps.peers) == 50
    assert ps.peers[0] == 1
    assert ps.cap_applied


def test_subject_without_sic_has_no_peers():
    u = {1: None, 2: "3571", 3: "3571"}
    ps = peers_by_sic(1, u)
    assert ps.peers == ()
    assert ps.sic is None
    assert ps.too_few


def test_companies_without_sic_are_not_peers():
    u = {1: "3571", 2: None, 3: "3571", 4: "3571", 5: "3571", 6: "3571", 7: "3571"}
    ps = peers_by_sic(1, u)
    assert 2 not in ps.peers


def test_hand_list_overrides_sic_and_drops_subject():
    u = universe(10)
    ps = resolve_peers(1, u, hand_list=[1, 9, 3, 9, 2])
    assert ps.source == "hand"
    assert ps.peers == (2, 3, 9)
    assert ps.too_few


def test_resolve_without_hand_list_uses_sic():
    ps = resolve_peers(1, universe(7))
    assert ps.source == "sic"
    assert len(ps.peers) == 6


def test_bad_cap_rejected():
    import pytest

    with pytest.raises(ValueError):
        peers_by_sic(1, universe(3), cap=0)
    with pytest.raises(ValueError):
        peers_from_hand_list(1, [2], cap=0)
