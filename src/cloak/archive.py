"""Pack a folder into a tar stream and unpack it safely."""

import os
import tarfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from .cipher import CloakError
from .stream import DecryptingReader


class UnsafeArchive(CloakError):
    """The archive is malformed or tries to do something dangerous."""


class UnsupportedFolder(CloakError):
    """The folder contains something we refuse to pack (symlinks, junctions)."""


def _raise(err: OSError) -> None:
    raise err


def _reject_link(path: Path) -> None:
    if path.is_symlink() or path.is_junction():
        raise UnsupportedFolder(f"Links and junctions are not supported: {path}")


def pack_folder(folder: str | os.PathLike, dst: BinaryIO) -> str:
    """Write `folder` as a tar stream into `dst` (anything with .write()).

    Returns the folder's name. Any problem (unreadable file, a link, ...) raises,
    because silently skipping a file would lose data once the original is deleted.
    """
    root = Path(os.path.abspath(folder))
    if not root.is_dir():
        raise ValueError(f"Not a folder: {root}")
    _reject_link(root)
    name = root.name
    if not name:
        raise ValueError("Cannot pack a drive root")

    with tarfile.open(fileobj=dst, mode="w|", format=tarfile.PAX_FORMAT) as tar:
        tar.add(root, arcname=name, recursive=False)
        for dirpath, dirnames, filenames in os.walk(root, onerror=_raise):
            dirnames.sort()      # deterministic order
            filenames.sort()
            for entry in [*dirnames, *filenames]:
                path = Path(dirpath) / entry
                _reject_link(path)
                arcname = (PurePosixPath(name) / path.relative_to(root).as_posix()).as_posix()
                tar.add(path, arcname=arcname, recursive=False)
    return name


def unpack_folder(src: DecryptingReader, dest_dir: str | os.PathLike) -> str:
    """Extract the archive into the existing, empty directory `dest_dir`.

    Returns the name of the single top-level folder that was created inside it.
    Files are written as they are decrypted, so on ANY error the caller must
    throw `dest_dir` away (Step 6 does this with a temp folder).
    """
    dest = Path(dest_dir)
    if not dest.is_dir():
        raise ValueError("Destination must be an existing directory")
    if any(dest.iterdir()):
        raise ValueError("Destination must be empty")

    top: str | None = None

    def _filter(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo:
        nonlocal top
        safe = tarfile.data_filter(member, path)   # blocks ../, absolute paths, bad links...
        parts = PurePosixPath(safe.name).parts
        if not parts or parts[0] in (".", ".."):
            raise UnsafeArchive(f"Bad entry name: {member.name!r}")
        if top is None:
            top = parts[0]
        elif parts[0] != top:
            raise UnsafeArchive("Archive has more than one top-level entry")
        return safe

    try:
        with tarfile.open(fileobj=src, mode="r|") as tar:
            tar.extractall(dest, filter=_filter)
    except tarfile.TarError as e:
        raise UnsafeArchive(f"Invalid or unsafe archive: {e}") from e

    # Tar stops reading at its end-of-archive marker, which can be BEFORE the last
    # encrypted chunk. Authenticate whatever is left, or an attacker could tamper
    # with (or cut off) the tail of the file unnoticed.
    src.drain()

    if top is None:
        raise UnsafeArchive("Archive is empty")
    return top