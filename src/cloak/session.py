"""Open a .locked file for editing, then lock it again safely when you are done.

How it stays safe:
  * the .locked file is KEPT while the folder is open (nothing is lost if the PC crashes);
  * locking again re-encrypts the folder, verifies the result, and only then atomically
    replaces the .locked file; the previous version is kept as <name>.locked.prev;
  * the working folder is deleted only after all of that succeeded;
  * if the .locked file was changed by something else meanwhile, nothing is overwritten;
  * once the new file has been saved, the session is over: a leftover (partly deleted)
    folder must never be locked again, or it would overwrite the complete version.
"""

import os
from pathlib import Path

from .errors import LockedFileChanged, SessionEnded
from .kdf import DEFAULT_PARAMS, KdfParams
from .vault import ProgressFn, lock_folder, unlock_file


def _fingerprint(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_size, st.st_mtime_ns, st.st_ino)


class EditSession:
    def __init__(self, locked: Path, working: Path, password: str,
                 fingerprint, keep_previous: bool = True) -> None:
        self.locked = locked
        self.working = working
        self.password = password
        self.keep_previous = keep_previous
        self._fingerprint = fingerprint
        self._ended = False

    @classmethod
    def open(
        cls,
        locked: str | os.PathLike,
        password: str,
        *,
        progress: ProgressFn | None = None,
        keep_previous: bool = True,
    ) -> "EditSession":
        """Unlock next to the .locked file, which stays where it is. Raises like unlock_file."""
        locked = Path(os.path.abspath(locked))
        before = _fingerprint(locked)
        working = unlock_file(locked, password, keep_locked=True, progress=progress)
        return cls(locked, working, password, before, keep_previous)

    @property
    def ended(self) -> bool:
        return self._ended

    def _end(self) -> None:
        self._ended = True
        self.password = ""      # best effort: Python cannot wipe strings from memory

    def relock(self, *, progress: ProgressFn | None = None,
               params: KdfParams = DEFAULT_PARAMS) -> Path:
        """Encrypt the working folder back into the same .locked file and remove the folder.

        Any error raised BEFORE the new file replaced the old one (wrong state, disk full,
        failed verification, cancellation, ...) leaves the folder and the old .locked file
        untouched, and relock() may simply be called again. PartialDelete means the new file
        IS saved but the folder could not be fully removed: the session is then over.
        """
        if self._ended:
            raise SessionEnded(
                "The changes were already saved to the .locked file. Delete the leftover "
                "folder yourself (do not lock it again: it may be incomplete)."
            )
        if _fingerprint(self.locked) != self._fingerprint:
            raise LockedFileChanged(
                f"'{self.locked.name}' was changed by something else while the folder was open, "
                "so Cloak will not overwrite it. Your unlocked folder was left as it is."
            )
        try:
            result = lock_folder(
                self.working, self.password, params,
                progress=progress,
                output=self.locked,
                replace=True,
                keep_previous=self.keep_previous,
                portable_names=False,       # the folder already exists on this system
            )
        except BaseException:
            if _fingerprint(self.locked) != self._fingerprint:
                self._end()                 # the new file was saved before the failure
            raise
        self._end()
        return result
