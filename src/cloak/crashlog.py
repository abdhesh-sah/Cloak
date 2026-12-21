"""A small crash log, because the packaged GUI has no console to show errors in.

Written to the Cloak folder inside %LOCALAPPDATA% (or in your home folder elsewhere).
Privacy: only the command word (lock / unlock / ...) and the traceback are logged,
never folder names, file names or passwords.
"""

import os
import sys
import time
import traceback
from pathlib import Path

from . import __version__

MAX_BYTES = 256 * 1024


def log_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Cloak" / "crash.log"


def log_exception(exc_type, exc, tb, path: Path | None = None) -> Path | None:
    """Append a traceback to the log. Returns the log path, or None if it could not be written.

    Never raises: logging a crash must not cause another one.
    """
    path = path or log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_BYTES:
            path.write_text("", encoding="utf-8")        # simple size cap: start over
        command = sys.argv[1:2]
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} cloak {__version__} command={command!r}\n")
            f.write("".join(traceback.format_exception(exc_type, exc, tb)))
        return path
    except OSError:
        return None
