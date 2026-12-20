import os
import stat
import sys
from pathlib import Path

import pytest

from cloak import vault
from cloak.cipher import CloakError, WrongPasswordOrCorrupted
from cloak.kdf import KdfParams
from cloak.vault import (
    InsufficientSpace,
    PartialDelete,
    TargetExists,
    UnsafeFolder,
    VerificationFailed,
    lock_folder,
    unlock_file,
)
from tests.test_archive import make_tree, snapshot

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Secret Photos"
    make_tree(f)
    return f


def names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


# ---------- the happy path ----------

def test_lock_then_unlock_roundtrip(tmp_path, folder):
    before = snapshot(folder)
    locked = lock_folder(folder, "pw", FAST)
    assert locked == tmp_path / "Secret Photos.locked"
    assert not folder.exists()
    assert names(tmp_path) == ["Secret Photos.locked"]       # no temp files left behind

    restored = unlock_file(locked, "pw")
    assert restored == folder
    assert snapshot(restored) == before
    assert names(tmp_path) == ["Secret Photos"]


def test_nepali_folder_name(tmp_path):
    f = tmp_path / "मेरो फोटो"
    make_tree(f)
    before = snapshot(f)
    restored = unlock_file(lock_folder(f, "pw", FAST), "pw")
    assert restored.name == "मेरो फोटो" and snapshot(restored) == before


def test_keep_locked_option(tmp_path, folder):
    locked = lock_folder(folder, "pw", FAST)
    unlock_file(locked, "pw", keep_locked=True)
    assert names(tmp_path) == ["Secret Photos", "Secret Photos.locked"]


def test_unlock_into_another_directory(tmp_path, folder):
    locked = lock_folder(folder, "pw", FAST)
    other = tmp_path / "elsewhere"
    other.mkdir()
    restored = unlock_file(locked, "pw", dest_parent=other)
    assert restored == other / "Secret Photos"
    assert names(other) == ["Secret Photos"]


def test_readonly_files_do_not_block_deletion(tmp_path, folder):
    os.chmod(folder / "docs" / "a.txt", stat.S_IREAD)
    lock_folder(folder, "pw", FAST)
    assert not folder.exists()


# ---------- unlock failures must change nothing ----------

def test_wrong_password_leaves_everything_untouched(tmp_path, folder):
    locked = lock_folder(folder, "right", FAST)
    before = locked.read_bytes()
    with pytest.raises(WrongPasswordOrCorrupted):
        unlock_file(locked, "wrong")
    assert locked.read_bytes() == before
    assert names(tmp_path) == ["Secret Photos.locked"]


def test_tampered_file_fails_and_cleans_up(tmp_path, folder):
    locked = lock_folder(folder, "pw", FAST)
    data = bytearray(locked.read_bytes())
    data[len(data) // 2] ^= 0x01
    locked.write_bytes(bytes(data))
    with pytest.raises(CloakError):
        unlock_file(locked, "pw")
    assert names(tmp_path) == ["Secret Photos.locked"]


def test_unlock_never_overwrites_existing_folder(tmp_path, folder):
    locked = lock_folder(folder, "pw", FAST)
    (tmp_path / "Secret Photos").mkdir()
    (tmp_path / "Secret Photos" / "mine.txt").write_text("keep me")
    with pytest.raises(TargetExists):
        unlock_file(locked, "pw")
    assert (tmp_path / "Secret Photos" / "mine.txt").read_text() == "keep me"
    assert names(tmp_path) == ["Secret Photos", "Secret Photos.locked"]


# ---------- lock failures must never lose the original ----------

def test_lock_refuses_to_replace_existing_locked_file(tmp_path, folder):
    (tmp_path / "Secret Photos.locked").write_bytes(b"precious")
    before = snapshot(folder)
    with pytest.raises(TargetExists):
        lock_folder(folder, "pw", FAST)
    assert snapshot(folder) == before
    assert (tmp_path / "Secret Photos.locked").read_bytes() == b"precious"


def test_failure_while_packing_keeps_original(tmp_path, folder, monkeypatch):
    def boom(root, dst):
        dst.write(b"partial data")
        raise OSError("disk exploded")

    monkeypatch.setattr(vault, "pack_folder", boom)
    before = snapshot(folder)
    with pytest.raises(OSError):
        lock_folder(folder, "pw", FAST)
    assert snapshot(folder) == before
    assert names(tmp_path) == ["Secret Photos"]


def test_failed_verification_keeps_original(tmp_path, folder, monkeypatch):
    def bad(path, password, expected, progress=None):
        raise VerificationFailed("nope")

    monkeypatch.setattr(vault, "_verify", bad)
    before = snapshot(folder)
    with pytest.raises(VerificationFailed):
        lock_folder(folder, "pw", FAST)
    assert snapshot(folder) == before
    assert names(tmp_path) == ["Secret Photos"]


def test_folder_changing_during_lock_is_detected(tmp_path, folder, monkeypatch):
    real_pack = vault.pack_folder

    def sneaky(root, dst):
        (Path(root) / "late.txt").write_text("added while locking")
        return real_pack(root, dst)

    monkeypatch.setattr(vault, "pack_folder", sneaky)
    with pytest.raises(VerificationFailed):
        lock_folder(folder, "pw", FAST)
    assert (folder / "late.txt").exists()
    assert names(tmp_path) == ["Secret Photos"]


def test_not_enough_disk_space(tmp_path, folder, monkeypatch):
    monkeypatch.setattr(vault, "_free_space", lambda p: 0)
    before = snapshot(folder)
    with pytest.raises(InsufficientSpace):
        lock_folder(folder, "pw", FAST)
    assert snapshot(folder) == before
    assert names(tmp_path) == ["Secret Photos"]


def test_empty_password_rejected_before_touching_anything(tmp_path, folder):
    before = snapshot(folder)
    with pytest.raises(ValueError):
        lock_folder(folder, "", FAST)
    assert snapshot(folder) == before
    assert names(tmp_path) == ["Secret Photos"]


def test_delete_failure_is_reported_but_locked_copy_is_safe(tmp_path, folder, monkeypatch):
    def fail(path):
        raise PermissionError("in use by another program")

    monkeypatch.setattr(vault, "_remove_tree", fail)
    with pytest.raises(PartialDelete):
        lock_folder(folder, "pw", FAST)
    assert (tmp_path / "Secret Photos.locked").exists()


# ---------- folders we refuse to lock ----------

def test_refuses_drive_root(tmp_path):
    with pytest.raises(UnsafeFolder):
        lock_folder(Path(tmp_path.anchor), "pw", FAST)


def test_refuses_current_directory(folder, monkeypatch):
    monkeypatch.chdir(folder)
    with pytest.raises(UnsafeFolder):
        lock_folder(folder, "pw", FAST)


def test_refuses_folder_containing_the_running_program(folder, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(folder / "app.exe"))
    with pytest.raises(UnsafeFolder):
        lock_folder(folder, "pw", FAST)


def test_refuses_home_folder(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    with pytest.raises(UnsafeFolder):
        lock_folder(home, "pw", FAST)


def test_refuses_folder_containing_home(tmp_path, monkeypatch):
    home = tmp_path / "outer" / "me"
    home.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    with pytest.raises(UnsafeFolder):
        lock_folder(tmp_path / "outer", "pw", FAST)