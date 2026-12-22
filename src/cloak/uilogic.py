"""GUI logic that needs no widgets, so it can be unit-tested on any machine (no Tk)."""

import os
import queue
import tempfile
import threading
from pathlib import Path

from .errors import Cancelled, CloakError, NotACloakFile, WrongPasswordOrCorrupted
from .policy import check_password_strength
from .vault import (
    InsufficientSpace,
    PartialDelete,
    TargetExists,
    UnsafeFolder,
    VerificationFailed,
)
from .archive import UnsupportedFolder


def describe_error(exc: BaseException) -> tuple[str, str]:
    """Turn an exception into a (title, message) a non-programmer can act on."""
    if isinstance(exc, Cancelled):
        return "Cancelled", "Cancelled. Nothing was changed."
    if isinstance(exc, WrongPasswordOrCorrupted):
        return "Wrong password", "Wrong password, or the file is damaged. Check Caps Lock and try again."
    if isinstance(exc, NotACloakFile):
        return "Not a Cloak file", "This file is not a valid Cloak file, or it is damaged."
    if isinstance(exc, TargetExists):
        return "Already exists", f"{exc}. Move or rename it, then try again. Nothing was changed."
    if isinstance(exc, UnsafeFolder):
        return "This folder cannot be locked", f"{exc}."
    if isinstance(exc, UnsupportedFolder):
        return "This folder cannot be locked", f"{exc}\n\nNothing was changed."
    if isinstance(exc, InsufficientSpace):
        return "Not enough disk space", f"{exc}. Nothing was changed."
    if isinstance(exc, VerificationFailed):
        return "Locking failed", f"{exc}\n\nYour original folder was NOT deleted."
    if isinstance(exc, PartialDelete):
        return "Done, but cleanup is needed", str(exc)
    if isinstance(exc, PermissionError):
        return "Access denied", (
            "A file or folder is protected or in use. Close any program using it "
            "(including File Explorer windows) and try again."
        )
    if isinstance(exc, CloakError):
        return "Cloak could not finish", str(exc)
    return "Unexpected error", f"{type(exc).__name__}: {exc}"


def lock_form_state(password: str, repeat: str, understood: bool) -> tuple[str, bool]:
    """(message to show under the fields, whether the Lock button may be pressed)."""
    problem = check_password_strength(password) if password else None
    if not password:
        message = "Tip: four or more random words make a strong password."
    elif problem:
        message = problem
    elif repeat and repeat != password:
        message = "Passwords do not match."
    else:
        message = ""
    ok = bool(password) and problem is None and password == repeat and understood
    return message, ok


def format_countdown(seconds: float) -> str:
    """99.4 -> '01:40' (rounded up, so it never shows 00:00 before it is really time)."""
    total = max(0, int(seconds) + (1 if seconds % 1 else 0))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def parse_idle_minutes(text, default: int = 10, lowest: int = 1, highest: int = 240) -> int:
    """Whatever the user typed in the minutes box -> a sane whole number of minutes."""
    try:
        value = int(float(str(text).strip()))
    except ValueError:
        return default
    return min(highest, max(lowest, value))


def detach_from_folder() -> None:
    """Move this process's working directory somewhere neutral.

    Windows will not delete a folder that some process still has as its current
    directory. Explorer can start us "inside" the folder being locked, which would
    make deleting the original fail, so the GUI calls this before doing any work.
    """
    for candidate in (Path.home(), Path(tempfile.gettempdir())):
        try:
            os.chdir(candidate)
            return
        except OSError:
            continue


class ProgressState:
    """Shared between the worker thread (writes) and the UI thread (reads)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._phase, self._done, self._total = "", 0, 0
        self._cancel = threading.Event()

    def callback(self, phase: str, done: int, total: int) -> None:
        """Pass this as `progress=` to lock_folder / unlock_file."""
        with self._lock:
            self._phase, self._done, self._total = phase, done, total
        if self._cancel.is_set():
            raise Cancelled("Cancelled")

    def request_cancel(self) -> None:
        self._cancel.set()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def snapshot(self) -> tuple[str, float]:
        """(human-readable status, fraction 0..1)."""
        with self._lock:
            phase, done, total = self._phase, self._done, self._total
        fraction = done / total if total else 0.0
        labels = {"encrypting": "Encrypting", "verifying": "Verifying", "decrypting": "Decrypting"}
        label = labels.get(phase, "Working")
        return f"{label}… {int(fraction * 100)}%", fraction


class BackgroundTask:
    """Run fn() on a worker thread. The UI thread polls for the result."""

    def __init__(self, fn):
        self._fn = fn
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run)  # not a daemon: it must finish

    def _run(self) -> None:
        try:
            self._queue.put(("ok", self._fn()))
        except Exception as exc:  # noqa: BLE001 - everything is reported to the UI
            self._queue.put(("error", exc))

    def start(self) -> None:
        self._thread.start()

    def poll(self):
        """Return None while running, then ("ok", value) or ("error", exception)."""
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None
