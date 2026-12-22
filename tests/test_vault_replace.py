# tests/test_vault_replace.py: updating an existing .locked file safely
import pytest

from cloak import vault
from cloak.errors import Cancelled
from cloak.kdf import KdfParams
from cloak.vault import TargetExists, VerificationFailed, lock_folder, unlock_file
from tests.test_archive import make_tree, snapshot

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!
PW = "correct horse battery"


def names(directory):
    return sorted(p.name for p in directory.iterdir())


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    return f


def test_replace_updates_the_file_and_keeps_the_old_version_as_prev(tmp_path, folder):
    old_content = snapshot(folder)
    locked = lock_folder(folder, PW, FAST, keep_original=True)
    old_bytes = locked.read_bytes()

    (folder / "new.txt").write_text("added later")
    new_content = snapshot(folder)
    lock_folder(folder, PW, FAST, replace=True)

    assert names(tmp_path) == ["Docs.locked", "Docs.locked.prev"]       # no temp files, folder gone
    assert (tmp_path / "Docs.locked.prev").read_bytes() == old_bytes
    out = tmp_path / "out"
    out.mkdir()
    assert snapshot(unlock_file(locked, PW, dest_parent=out, keep_locked=True)) == new_content
    out2 = tmp_path / "out2"
    out2.mkdir()
    prev = unlock_file(tmp_path / "Docs.locked.prev", PW, dest_parent=out2, keep_locked=True)
    assert snapshot(prev) == old_content


def test_without_replace_an_existing_file_is_never_touched(tmp_path, folder):
    locked = lock_folder(folder, PW, FAST, keep_original=True)
    before = locked.read_bytes()
    with pytest.raises(TargetExists):
        lock_folder(folder, PW, FAST)
    assert locked.read_bytes() == before and names(tmp_path) == ["Docs", "Docs.locked"]


def test_only_one_previous_generation_is_kept(tmp_path, folder):
    lock_folder(folder, PW, FAST, keep_original=True)
    for i in range(3):
        (folder / f"v{i}.txt").write_text(str(i))
        lock_folder(folder, PW, FAST, replace=True, keep_original=True)
    assert names(tmp_path) == ["Docs", "Docs.locked", "Docs.locked.prev"]


def test_keep_previous_can_be_switched_off(tmp_path, folder):
    lock_folder(folder, PW, FAST, keep_original=True)
    lock_folder(folder, PW, FAST, replace=True, keep_previous=False)
    assert names(tmp_path) == ["Docs.locked"]


def test_replace_with_nothing_to_replace_is_a_normal_lock(tmp_path, folder):
    lock_folder(folder, PW, FAST, replace=True)
    assert names(tmp_path) == ["Docs.locked"]


def test_failed_verification_leaves_the_old_file_and_the_folder(tmp_path, folder, monkeypatch):
    locked = lock_folder(folder, PW, FAST, keep_original=True)
    before = locked.read_bytes()
    (folder / "changed.txt").write_text("x")

    def bad(path, password, expected, progress=None):
        raise VerificationFailed("nope")

    monkeypatch.setattr(vault, "_verify", bad)
    with pytest.raises(VerificationFailed):
        lock_folder(folder, PW, FAST, replace=True)
    assert locked.read_bytes() == before
    assert names(tmp_path) == ["Docs", "Docs.locked"]               # no .prev, no temp file
    assert (folder / "changed.txt").exists()


def test_cancel_leaves_everything_as_it_was(tmp_path, folder):
    locked = lock_folder(folder, PW, FAST, keep_original=True)
    before, tree = locked.read_bytes(), snapshot(folder)

    def stop(phase, done, total):
        if phase == "verifying" and done > 0:
            raise Cancelled("stop")

    with pytest.raises(Cancelled):
        lock_folder(folder, PW, FAST, replace=True, progress=stop)
    assert locked.read_bytes() == before and snapshot(folder) == tree
    assert names(tmp_path) == ["Docs", "Docs.locked"]


def test_explicit_output_path(tmp_path, folder):
    elsewhere = tmp_path / "vault"
    elsewhere.mkdir()
    result = lock_folder(folder, PW, FAST, output=elsewhere / "mine.locked")
    assert result == elsewhere / "mine.locked" and names(tmp_path) == ["vault"]
    assert names(elsewhere) == ["mine.locked"]


def test_output_inside_the_folder_is_refused(tmp_path, folder):
    before = snapshot(folder)
    with pytest.raises(ValueError):
        lock_folder(folder, PW, FAST, output=folder / "inside.locked")
    assert snapshot(folder) == before


def test_output_and_anonymous_cannot_be_combined(tmp_path, folder):
    with pytest.raises(ValueError):
        lock_folder(folder, PW, FAST, output=tmp_path / "x.locked", anonymous=True)


def test_replace_refuses_a_directory_in_the_way(tmp_path, folder):
    (tmp_path / "Docs.locked").mkdir()
    with pytest.raises(ValueError):
        lock_folder(folder, PW, FAST, replace=True)
    assert folder.exists()
