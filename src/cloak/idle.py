"""Detect "the user walked away": no keyboard or mouse input for a while."""

import sys
import time
from collections.abc import Callable


def seconds_since_input() -> float | None:
    """Seconds since the last keyboard or mouse input anywhere on this PC.

    Windows only; returns None where that is unknown (other systems, or an API failure).
    """
    if sys.platform != "win32":
        return None
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    ctypes.windll.kernel32.GetTickCount.restype = ctypes.c_uint
    millis = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF  # tick count wraps
    return millis / 1000.0


class IdleTimer:
    """Says when it is time to lock again.

    expired() is True when there has been no input for `idle_seconds` AND no "hold" is
    active. Where input idle time is unknown it degrades to a plain countdown from the
    last reset, so it always eventually expires.
    """

    def __init__(
        self,
        idle_seconds: float,
        *,
        input_idle: Callable[[], float | None] = seconds_since_input,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if idle_seconds <= 0:
            raise ValueError("idle_seconds must be positive")
        self._timeout = idle_seconds
        self._input_idle = input_idle
        self._clock = clock
        self._started = clock()
        self._hold_until = self._started

    def hold(self, seconds: float) -> None:
        """Do not expire for at least `seconds` from now ("keep open 15 more minutes")."""
        self._hold_until = max(self._hold_until, self._clock() + seconds)

    def _idle_now(self) -> float:
        since_start = self._clock() - self._started
        idle = self._input_idle()
        return since_start if idle is None else min(idle, since_start)

    def remaining(self) -> float:
        """Seconds until it locks if the user stays idle from now on (never negative)."""
        now = self._clock()
        return max(0.0, self._hold_until - now, self._timeout - self._idle_now())

    def expired(self) -> bool:
        return self.remaining() <= 0.0
