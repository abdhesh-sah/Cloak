import io
import os
import tarfile
from pathlib import Path

import pytest

from cloak.archive import UnsafeArchive, UnsupportedFolder, pack_folder, unpack_folder
from cloak.cipher import CloakError, WrongPasswordOrCorrupted
from cloak.kdf import KdfParams
from cloak.stream import DecryptingReader, EncryptingWriter

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!


def make_tree(root: Path) -> None:
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.txt").write_text("hello", encoding="utf-8")
    (root / "docs" / "नेपाली.txt").write_text("नमस्ते", encoding="utf-8")
    (root / "empty_dir").mkdir()
    (root / "big.bin").write_bytes(os.urandom(100_000))
    (root / "zero.txt").write_bytes(b"")
    (root / "with space & symbols!.txt").write_text("x", encoding="utf-8")


def snapshot(root: Path) -> dict:
    return {
        p.relative_to(root).as_posix(): (None if p.is_dir() else p.read_bytes())
        for p in sorted(root.rglob("*"))
    }


def lock_to_bytes(folder: Path) -> bytes:
    out = io.BytesIO()
    with EncryptingWriter(out, "pw", FAST, chunk_size=4096) as writer:
        pack_folder(folder, writer)
    return out.getvalue()


def unlock_bytes(blob: bytes, dest: Path, password: str = "pw") -> str:
    return unpack_folder(DecryptingReader(io.BytesIO(blob), password), dest)


def evil_blob(members) -> bytes:
    """Build an encrypted archive by hand. members: (name, symlink_target_or_None)."""
    out = io.BytesIO()
    with EncryptingWriter(out, "pw", FAST, chunk_size=4096) as writer:
        with tarfile.open(fileobj=writer, mode="w|", format=tarfile.PAX_FORMAT) as tar:
            for name, link in members:
                info = tarfile.TarInfo(name)
                if link is None:
                    info.size = 5
                    tar.addfile(info, io.BytesIO(b"pwned"))
                else:
                    info.type = tarfile.SYMTYPE
                    info.linkname = link
                    tar.addfile(info)
    return out.getvalue()


@pytest.fixture
def dest(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    return d


def test_roundtrip(tmp_path, dest):
    src = tmp_path / "Secret Photos"
    make_tree(src)
    top = unlock_bytes(lock_to_bytes(src), dest)
    assert top == "Secret Photos"
    assert snapshot(dest / top) == snapshot(src)


def test_roundtrip_empty_folder(tmp_path, dest):
    src = tmp_path / "Nothing"
    src.mkdir()
    top = unlock_bytes(lock_to_bytes(src), dest)
    assert top == "Nothing" and (dest / top).is_dir()


def test_modification_time_preserved(tmp_path, dest):
    src = tmp_path / "Dated"
    src.mkdir()
    f = src / "old.txt"
    f.write_text("x")
    os.utime(f, (1_600_000_000, 1_600_000_000))
    top = unlock_bytes(lock_to_bytes(src), dest)
    assert int((dest / top / "old.txt").stat().st_mtime) == 1_600_000_000


def test_roundtrip_through_real_files(tmp_path, dest):
    src = tmp_path / "Real"
    make_tree(src)
    locked = tmp_path / "Real.locked"
    with open(locked, "wb") as f, EncryptingWriter(f, "pw", FAST) as writer:
        pack_folder(src, writer)
    with open(locked, "rb") as f:
        top = unpack_folder(DecryptingReader(f, "pw"), dest)
    assert snapshot(dest / top) == snapshot(src)


def test_wrong_password_rejected(tmp_path, dest):
    src = tmp_path / "Locked"
    make_tree(src)
    with pytest.raises(WrongPasswordOrCorrupted):
        unlock_bytes(lock_to_bytes(src), dest, "wrong")


@pytest.mark.parametrize("where", ["header", "middle", "last_byte"])
def test_tampering_detected_anywhere(tmp_path, dest, where):
    src = tmp_path / "T"
    make_tree(src)
    blob = bytearray(lock_to_bytes(src))
    index = {"header": 10, "middle": len(blob) // 2, "last_byte": len(blob) - 1}[where]
    blob[index] ^= 0x01
    with pytest.raises(CloakError):
        unlock_bytes(bytes(blob), dest)


@pytest.mark.parametrize("cut", [1, 100, 5000, 20000])
def test_truncation_detected(tmp_path, dest, cut):
    src = tmp_path / "T"
    make_tree(src)
    with pytest.raises(CloakError):
        unlock_bytes(lock_to_bytes(src)[:-cut], dest)


@pytest.mark.parametrize("name", ["../evil.txt", "top/../../evil.txt"])
def test_path_traversal_blocked(tmp_path, dest, name):
    with pytest.raises(UnsafeArchive):
        unlock_bytes(evil_blob([(name, None)]), dest)
    assert not (tmp_path / "evil.txt").exists()


def test_symlink_escape_blocked(dest):
    with pytest.raises(UnsafeArchive):
        unlock_bytes(evil_blob([("top/link", "../../outside")]), dest)


def test_multiple_top_level_entries_blocked(dest):
    with pytest.raises(UnsafeArchive):
        unlock_bytes(evil_blob([("a/f.txt", None), ("b/f.txt", None)]), dest)


def test_symlink_in_folder_refused_when_packing(tmp_path):
    src = tmp_path / "HasLink"
    src.mkdir()
    (src / "real.txt").write_text("x")
    try:
        os.symlink(src / "real.txt", src / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("Cannot create symlinks here (Windows needs Developer Mode or admin)")
    with pytest.raises(UnsupportedFolder):
        lock_to_bytes(src)


def test_destination_must_be_empty(tmp_path, dest):
    src = tmp_path / "S"
    make_tree(src)
    blob = lock_to_bytes(src)
    (dest / "already_here.txt").write_text("x")
    with pytest.raises(ValueError):
        unlock_bytes(blob, dest)


def test_packing_missing_folder_fails(tmp_path):
    with pytest.raises(ValueError):
        lock_to_bytes(tmp_path / "does-not-exist")