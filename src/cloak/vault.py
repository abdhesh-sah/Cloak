"""High-level lock / unlock: the safe pipeline around archive + stream."""

import os
import secrets
import shutil
import stat
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from .archive import UnsafeArchive, check_portable_names, pack_folder, unpack_folder
from .errors import CloakError, NotACloakFile, WrongPasswordOrCorrupted
from .kdf import DEFAULT_PARAMS, KdfParams
from .stream import DEFAULT_CHUNK_SIZE, DecryptingReader, EncryptingWriter

LOCKED_SUFFIX = ".locked"

# progress(phase, done, total): phase is "encrypting", "verifying" or "decrypting";
# done/total are bytes. The callback may raise Cancelled to stop safely: nothing is
# deleted until after the last phase that reports progress.
ProgressFn = Callable[[str, int, int], None]


class UnsafeFolder(CloakError):
    """Refusing to lock this folder (system folder, in use, link, ...)."""


class InsufficientSpace(CloakError):
    """Not enough free disk space to lock safely."""


class TargetExists(CloakError):
    """The output path already exists; we never overwrite."""


class VerificationFailed(CloakError):
    """The encrypted copy did not match the folder. The original was NOT touched."""


class PartialDelete(CloakError):
    """The operation succeeded, but the leftover file or folder could not be deleted."""


# ---------- progress plumbing ----------

class _Meter:
    """Counts bytes and calls `progress` at most ~20 times per second."""

    def __init__(self, phase: str, total: int, progress: ProgressFn | None):
        self._phase, self._total, self._progress = phase, max(total, 1), progress
        self._done = 0
        self._last = 0.0
        if progress:
            progress(phase, 0, self._total)

    def advance(self, n: int) -> None:
        self._done += n
        if self._progress is None:
            return
        now = time.monotonic()
        if now - self._last >= 0.05 or self._done >= self._total:
            self._last = now
            self._progress(self._phase, min(self._done, self._total), self._total)


class _CountingWriter:
    def __init__(self, inner, meter: _Meter):
        self._inner, self._meter = inner, meter

    def write(self, data) -> int:
        self._meter.advance(len(data))
        return self._inner.write(data)


class _CountingReader:
    def __init__(self, inner, meter: _Meter):
        self._inner, self._meter = inner, meter

    def read(self, n: int = -1) -> bytes:
        data = self._inner.read(n)
        self._meter.advance(len(data))
        return data


# ---------- helpers ----------

def _manifest(root: Path) -> dict[str, int | None]:
    """Map relative path -> size (None for directories). '' is the folder itself."""
    def _raise(err: OSError) -> None:
        raise err

    result: dict[str, int | None] = {"": None}
    for dirpath, dirnames, filenames in os.walk(root, onerror=_raise):
        base = Path(dirpath)
        for d in dirnames:
            result[(base / d).relative_to(root).as_posix()] = None
        for f in filenames:
            path = base / f
            result[path.relative_to(root).as_posix()] = path.stat().st_size
    return result


def _system_dirs() -> list[Path]:
    found = []
    for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(var)
        if value:
            found.append(Path(value))
    return found


def _check_safe_to_lock(root: Path) -> None:
    if root.is_symlink() or root.is_junction():
        raise UnsafeFolder("Links and junctions cannot be locked")
    if root.parent == root:
        raise UnsafeFolder("A whole drive cannot be locked")
    for p in _system_dirs():
        if root == p or root.is_relative_to(p) or p.is_relative_to(root):
            raise UnsafeFolder(f"This is, is inside, or contains a system folder: {p}")
    home = Path.home()
    if root == home or home.is_relative_to(root):
        raise UnsafeFolder("Your user profile folder cannot be locked")
    for busy in (Path.cwd(), Path(sys.executable)):
        if busy.is_relative_to(root):
            raise UnsafeFolder(
                "This folder is in use by the running program "
                "(current directory or program location)"
            )


def _free_space(path: Path) -> int:
    return shutil.disk_usage(path).free


def _check_space(parent: Path, expected: dict[str, int | None]) -> None:
    needed = sum(s or 0 for s in expected.values()) + 2048 * len(expected) + (16 << 20)
    free = _free_space(parent)
    if free < needed:
        raise InsufficientSpace(
            f"Need about {needed >> 20} MB free next to the folder, only {free >> 20} MB available"
        )


def _check_space_to_unlock(parent: Path, locked_size: int) -> None:
    """The restored files can never be bigger than the encrypted file, plus a margin."""
    needed = locked_size + (16 << 20)
    free = _free_space(parent)
    if free < needed:
        raise InsufficientSpace(
            f"Need about {needed >> 20} MB free in {parent}, only {free >> 20} MB available"
        )


def _verify(
    path: Path,
    password: str,
    expected: dict[str, int | None],
    progress: ProgressFn | None = None,
) -> None:
    """Decrypt the finished file from scratch and check it matches the manifest."""
    found: dict[str, int | None] = {}
    try:
        with open(path, "rb") as f:
            meter = _Meter("verifying", path.stat().st_size, progress)
            reader = DecryptingReader(_CountingReader(f, meter), password)
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                for member in tar:
                    parts = PurePosixPath(member.name).parts
                    rel = "/".join(parts[1:])
                    if member.isdir():
                        found[rel] = None
                    elif member.isfile():
                        size = 0
                        data = tar.extractfile(member)
                        while block := data.read(1 << 20):
                            size += len(block)
                        found[rel] = size
                    else:
                        raise VerificationFailed(f"Unexpected entry type: {member.name!r}")
            reader.drain()
    except (tarfile.TarError, WrongPasswordOrCorrupted, NotACloakFile) as e:
        raise VerificationFailed(f"The encrypted copy could not be read back: {e}") from e
    if found != expected:
        raise VerificationFailed(
            "The encrypted copy does not match the folder "
            "(did files change while locking?)"
        )


def _keep_previous_version(final: Path) -> None:
    """Keep the current file as <name>.prev (one generation) before it is replaced.

    A hard link costs no extra space; where the file system has none (FAT, exFAT)
    the file is copied instead. If this fails, the caller aborts: better no update
    than an update that cannot be undone.
    """
    prev = final.with_name(final.name + ".prev")
    staging = final.with_name(f".cloak-prev-{secrets.token_hex(4)}.tmp")
    try:
        try:
            os.link(final, staging)
        except OSError:
            shutil.copy2(final, staging)
        os.replace(staging, prev)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise


def _make_writable_and_retry(func, path, exc) -> None:
    os.chmod(path, stat.S_IWRITE)     # Windows refuses to delete read-only files
    func(path)


def _remove_tree(path: Path) -> None:
    shutil.rmtree(path, onexc=_make_writable_and_retry)


# ---------- public API ----------

def lock_folder(
    folder: str | os.PathLike,
    password: str,
    params: KdfParams = DEFAULT_PARAMS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    *,
    progress: ProgressFn | None = None,
    anonymous: bool = False,
    portable_names: bool = True,
    keep_original: bool = False,
    output: str | os.PathLike | None = None,
    replace: bool = False,
    keep_previous: bool = True,
) -> Path:
    """Lock `folder` into `<folder>.locked` next to it, then delete the original.

    The original is deleted only after the encrypted copy has been written,
    flushed to disk, read back and verified. Returns the path of the .locked file.

    anonymous=True names the output `locked-<random>.locked` so the file name does not
    reveal the folder name (the real name is stored inside, encrypted, and restored on
    unlock). portable_names=True refuses names Windows cannot create.
    keep_original=True leaves the original folder in place (a safe first test run):
    the encrypted copy is still written and verified, but nothing is deleted.
    output=<path> chooses the .locked file instead of `<folder>.locked`.
    replace=True lets the output replace an existing .locked file, atomically and only
    after the new one is verified; with keep_previous=True the old file survives as
    `<name>.prev` (one generation), so a mistake can be undone.
    `progress` may raise Cancelled at any point before the original is deleted.
    """
    if not password:
        raise ValueError("Password must not be empty")
    root = Path(os.path.abspath(folder))
    if not root.is_dir():
        raise ValueError(f"Not a folder: {root}")
    _check_safe_to_lock(root)

    if output is not None:
        if anonymous:
            raise ValueError("anonymous and output cannot be combined")
        final = Path(os.path.abspath(output))
        if not final.parent.is_dir():
            raise ValueError(f"Not a folder: {final.parent}")
        if final == root or final.is_relative_to(root):
            raise ValueError("The output file cannot be inside the folder being locked")
    elif anonymous:
        while True:
            final = root.with_name(f"locked-{secrets.token_hex(4)}{LOCKED_SUFFIX}")
            if not os.path.lexists(final):
                break
    else:
        final = root.with_name(root.name + LOCKED_SUFFIX)
    if os.path.lexists(final):
        if not replace:
            raise TargetExists(f"{final.name} already exists")
        if not final.is_file():
            raise ValueError(f"Not a file: {final}")

    expected = _manifest(root)
    if portable_names:
        check_portable_names(rel for rel in expected if rel)
    _check_space(final.parent, expected)

    fd, tmp_name = tempfile.mkstemp(dir=final.parent, prefix=".cloak-", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            with EncryptingWriter(f, password, params, chunk_size) as writer:
                total = sum(s or 0 for s in expected.values()) + 1024 * len(expected)
                pack_folder(root, _CountingWriter(writer, _Meter("encrypting", total, progress)))
            f.flush()
            os.fsync(f.fileno())
        _verify(tmp, password, expected, progress)
        if os.path.lexists(final):
            if not replace:
                raise TargetExists(f"{final.name} already exists")
            if keep_previous:
                _keep_previous_version(final)
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    if keep_original:
        return final

    try:
        _remove_tree(root)
    except OSError as e:
        raise PartialDelete(
            f"Your folder IS safely locked in '{final}', but the original could not be "
            f"fully deleted ({e}). Close any program using its files "
            f"(including File Explorer windows) and delete it manually."
        ) from e
    return final


def unlock_file(
    locked: str | os.PathLike,
    password: str,
    dest_parent: str | os.PathLike | None = None,
    keep_locked: bool = False,
    *,
    progress: ProgressFn | None = None,
) -> Path:
    """Restore the folder stored in a .locked file. Returns the restored folder's path.

    Never overwrites an existing folder. On any error (or cancellation) the .locked
    file is untouched and nothing is left behind.
    """
    locked = Path(os.path.abspath(locked))
    if not locked.is_file():
        raise ValueError(f"Not a file: {locked}")
    parent = Path(os.path.abspath(dest_parent)) if dest_parent else locked.parent
    if not parent.is_dir():
        raise ValueError(f"Not a folder: {parent}")

    _check_space_to_unlock(parent, locked.stat().st_size)

    tmpdir = Path(tempfile.mkdtemp(dir=parent, prefix=".cloak-unlock-"))
    try:
        with open(locked, "rb") as f:
            meter = _Meter("decrypting", locked.stat().st_size, progress)
            top = unpack_folder(DecryptingReader(_CountingReader(f, meter), password), tmpdir)
        if top in (".", "..") or Path(top).name != top:
            raise UnsafeArchive(f"Bad folder name in archive: {top!r}")
        target = parent / top
        if os.path.lexists(target):
            raise TargetExists(f"'{top}' already exists in {parent}")
        os.rename(tmpdir / top, target)
    except BaseException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    shutil.rmtree(tmpdir, ignore_errors=True)  # the (now empty) temp directory

    if not keep_locked:
        try:
            locked.unlink()
        except OSError as e:
            raise PartialDelete(
                f"Your folder was restored to '{target}', but the .locked file "
                f"could not be deleted ({e})."
            ) from e
    return target