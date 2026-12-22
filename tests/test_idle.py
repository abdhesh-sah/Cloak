import sys

import pytest

from cloak.idle import IdleTimer, seconds_since_input


class Fake:
    """A controllable clock plus a controllable 'seconds since last input'."""

    def __init__(self):
        self.now = 1000.0
        self.last_input = self.now          # the user just did something

    def clock(self):
        return self.now

    def idle(self):
        return self.now - self.last_input

    def wait(self, seconds):
        self.now += seconds

    def type_something(self):
        self.last_input = self.now


@pytest.fixture
def fake():
    return Fake()


def make(fake, minutes=10):
    return IdleTimer(minutes * 60, input_idle=fake.idle, clock=fake.clock)


def test_does_not_expire_while_the_user_is_active(fake):
    timer = make(fake)
    for _ in range(100):
        fake.wait(60)
        fake.type_something()
        assert not timer.expired()


def test_expires_after_the_idle_time(fake):
    timer = make(fake)
    fake.wait(9 * 60)
    assert not timer.expired() and 59 <= timer.remaining() <= 61
    fake.wait(61)
    assert timer.expired() and timer.remaining() == 0


def test_activity_restarts_the_countdown(fake):
    timer = make(fake)
    fake.wait(9 * 60)
    fake.type_something()
    fake.wait(9 * 60)
    assert not timer.expired()
    fake.wait(2 * 60)
    assert timer.expired()


def test_hold_postpones_expiry(fake):
    timer = make(fake)
    fake.wait(9 * 60)
    timer.hold(15 * 60)
    fake.wait(14 * 60)
    assert not timer.expired()
    fake.wait(2 * 60)
    assert timer.expired()


def test_hold_never_shortens_an_existing_hold(fake):
    timer = make(fake)
    timer.hold(60 * 60)
    timer.hold(1)
    fake.wait(30 * 60)
    assert not timer.expired()


def test_input_idle_from_before_the_session_does_not_count(fake):
    fake.last_input = fake.now - 3600        # the user was away for an hour before opening it
    timer = make(fake)
    assert not timer.expired() and timer.remaining() >= 9 * 60


def test_without_idle_information_it_is_a_plain_countdown(fake):
    timer = IdleTimer(600, input_idle=lambda: None, clock=fake.clock)
    fake.wait(599)
    assert not timer.expired()
    fake.wait(2)
    assert timer.expired()


def test_zero_or_negative_timeout_is_rejected():
    with pytest.raises(ValueError):
        IdleTimer(0)


@pytest.mark.skipif(sys.platform == "win32", reason="the other systems return None")
def test_input_idle_is_unknown_off_windows():
    assert seconds_since_input() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_input_idle_is_a_sane_number_on_windows():
    value = seconds_since_input()
    assert value is None or 0 <= value < 10 * 365 * 24 * 3600
