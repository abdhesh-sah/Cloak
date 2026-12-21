import threading
import time

import pytest

from cloak.errors import CloakError, NotACloakFile, WrongPasswordOrCorrupted
from cloak.uilogic import BackgroundTask, describe_error   # not cloak.gui: that needs Tk
from cloak.vault import (
    InsufficientSpace, PartialDelete, TargetExists, UnsafeFolder, VerificationFailed,
)


def wait(task, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        result = task.poll()
        if result is not None:
            return result
        time.sleep(0.01)
    raise AssertionError("task did not finish")


def test_background_task_returns_value():
    task = BackgroundTask(lambda: 42)
    task.start()
    assert wait(task) == ("ok", 42)


def test_background_task_reports_exception():
    def boom():
        raise ValueError("bad")

    task = BackgroundTask(boom)
    task.start()
    status, value = wait(task)
    assert status == "error" and isinstance(value, ValueError)


def test_poll_returns_none_while_running():
    gate = threading.Event()
    task = BackgroundTask(lambda: gate.wait(3))
    task.start()
    assert task.poll() is None
    gate.set()
    assert wait(task)[0] == "ok"


@pytest.mark.parametrize("exc, title", [
    (WrongPasswordOrCorrupted("x"), "Wrong password"),
    (NotACloakFile("x"), "Not a Cloak file"),
    (TargetExists("x"), "Already exists"),
    (UnsafeFolder("x"), "This folder cannot be locked"),
    (InsufficientSpace("x"), "Not enough disk space"),
    (VerificationFailed("x"), "Locking failed"),
    (PartialDelete("x"), "Done, but cleanup is needed"),
    (PermissionError("x"), "Access denied"),
    (CloakError("x"), "Cloak could not finish"),
])
def test_error_titles(exc, title):
    assert describe_error(exc)[0] == title


def test_failed_verification_reassures_about_the_original():
    assert "NOT deleted" in describe_error(VerificationFailed("mismatch"))[1]


def test_unknown_errors_are_still_described():
    title, message = describe_error(RuntimeError("boom"))
    assert title == "Unexpected error" and "RuntimeError" in message and "boom" in message