# tests/test_uilogic.py: GUI logic that needs no Tk, so it runs everywhere (CI included)
import pytest

from cloak.errors import Cancelled, CloakError, WrongPasswordOrCorrupted
from cloak.uilogic import ProgressState, describe_error, lock_form_state

GOOD = "correct horse battery staple"


def test_empty_form_shows_tip_and_disables_button():
    message, ok = lock_form_state("", "", False)
    assert "Tip" in message and not ok


def test_weak_password_explained_and_blocked():
    message, ok = lock_form_state("short", "short", True)
    assert "Too short" in message and not ok


def test_mismatch_is_reported():
    message, ok = lock_form_state(GOOD, "different", True)
    assert message == "Passwords do not match." and not ok


def test_must_tick_the_understood_box():
    message, ok = lock_form_state(GOOD, GOOD, False)
    assert message == "" and not ok


def test_valid_form_enables_button():
    assert lock_form_state(GOOD, GOOD, True) == ("", True)


def test_progress_state_reports_fraction_and_label():
    state = ProgressState()
    state.callback("encrypting", 50, 200)
    text, fraction = state.snapshot()
    assert fraction == 0.25 and text.startswith("Encrypting") and "25%" in text


def test_progress_state_cancel_raises_in_worker_thread_callback():
    state = ProgressState()
    state.callback("encrypting", 1, 10)           # fine before cancel
    state.request_cancel()
    assert state.cancel_requested
    with pytest.raises(Cancelled):
        state.callback("encrypting", 2, 10)


def test_cancelled_has_friendly_message_and_is_a_cloak_error():
    title, message = describe_error(Cancelled("x"))
    assert title == "Cancelled" and "Nothing was changed" in message
    assert isinstance(Cancelled("x"), CloakError)


def test_wrong_password_message_mentions_caps_lock():
    assert "Caps Lock" in describe_error(WrongPasswordOrCorrupted())[1]


# ---------- session helpers ----------

import pytest as _pytest  # noqa: E402

from cloak.uilogic import format_countdown, parse_idle_minutes  # noqa: E402


@_pytest.mark.parametrize("seconds, text", [
    (0, "00:00"), (0.2, "00:01"), (59, "00:59"), (61, "01:01"),
    (600, "10:00"), (3599.5, "1:00:00"), (3661, "1:01:01"), (-5, "00:00"),
])
def test_format_countdown(seconds, text):
    assert format_countdown(seconds) == text


@_pytest.mark.parametrize("typed, minutes", [
    ("10", 10), (" 25 ", 25), (7, 7), ("0", 1), ("-3", 1), ("9999", 240),
    ("abc", 10), ("", 10), ("5.9", 5),
])
def test_parse_idle_minutes(typed, minutes):
    assert parse_idle_minutes(typed) == minutes
