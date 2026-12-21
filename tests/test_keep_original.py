# tests/test_keep_original.py: the "safe first test run" mode: nothing is ever deleted
import pytest

from cloak import cli
from cloak.errors import Cancelled
from cloak.kdf import KdfParams
from cloak.vault import TargetExists, lock_folder, unlock_file
from tests.test_archive import make_tree, snapshot

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!
PW = "correct horse battery"


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    return f


def names(directory):
    return sorted(p.name for p in directory.iterdir())


def test_original_is_kept_and_the_copy_still_unlocks(tmp_path, folder):
    before = snapshot(folder)
    locked = lock_folder(folder, PW, FAST, keep_original=True)
    assert snapshot(folder) == before                       # untouched
    assert names(tmp_path) == ["Docs", "Docs.locked"]      # no temp files left behind

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    restored = unlock_file(locked, PW, dest_parent=elsewhere, keep_locked=True)
    assert snapshot(restored) == before


def test_unlocking_next_to_a_kept_original_refuses_instead_of_overwriting(tmp_path, folder):
    before = snapshot(folder)
    locked = lock_folder(folder, PW, FAST, keep_original=True)
    with pytest.raises(TargetExists):
        unlock_file(locked, PW)
    assert snapshot(folder) == before and names(tmp_path) == ["Docs", "Docs.locked"]


def test_keep_original_is_still_verified_and_cancellable(tmp_path, folder):
    before = snapshot(folder)

    def cancel(phase, done, total):
        if phase == "verifying" and done > 0:
            raise Cancelled("stop")

    with pytest.raises(Cancelled):
        lock_folder(folder, PW, FAST, progress=cancel, keep_original=True)
    assert snapshot(folder) == before and names(tmp_path) == ["Docs"]


def test_default_still_deletes_the_original(tmp_path, folder):
    lock_folder(folder, PW, FAST)
    assert names(tmp_path) == ["Docs.locked"]


def test_cli_flag(tmp_path, folder, monkeypatch):
    before = snapshot(folder)
    answers = iter([PW, PW])
    monkeypatch.setattr(cli, "_ask", lambda prompt="": next(answers))
    assert cli.main(["lock", str(folder), "--yes", "--keep-original"]) == 0
    assert snapshot(folder) == before and names(tmp_path) == ["Docs", "Docs.locked"]
