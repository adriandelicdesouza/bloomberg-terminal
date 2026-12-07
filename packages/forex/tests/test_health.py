import subprocess

from forex.fxdata.cli import _tunnel_state


class FakeSystemctl:
    def __init__(self, states):
        self.states = list(states)
        self.calls = 0

    def __call__(self, cmd, capture_output, text):
        self.calls += 1
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return subprocess.CompletedProcess(cmd, 0, stdout=state + "\n", stderr="")


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


def test_tunnel_active_first_call_no_sleep():
    run = FakeSystemctl(["active"])
    clk = FakeClock()
    assert _tunnel_state(run=run, clock=clk.clock, sleep=clk.sleep) == "active"
    assert clk.sleeps == []
    assert run.calls == 1


def test_tunnel_inactive_then_active_after_two_sleeps():
    run = FakeSystemctl(["inactive", "inactive", "active"])
    clk = FakeClock()
    assert (
        _tunnel_state(run=run, poll_s=5.0, clock=clk.clock, sleep=clk.sleep) == "active"
    )
    assert clk.sleeps == [5.0, 5.0]
    assert run.calls == 3


def test_tunnel_never_active_returns_last_state_at_deadline():
    run = FakeSystemctl(["inactive"])
    clk = FakeClock()
    assert (
        _tunnel_state(wait_s=60, poll_s=5.0, run=run, clock=clk.clock, sleep=clk.sleep)
        == "inactive"
    )
    assert clk.now >= 60
    assert len(clk.sleeps) == 12
