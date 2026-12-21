# tests/test_features.py: progress, cancel, anonymous names, portability, unlock space
import os
from pathlib import Path

import pytest

from cloak import vault
from cloak.archive import UnsupportedFolder, check_portable_names, portability_problem
from cloak.errors import Cancelled
from cloak.kdf import KdfParams
from cloak.vault import InsufficientSpace, lock_folder, unlock_file
from tests.test_archive import make_tree, snapshot

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!
PW = "correct horse battery"


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    return f


def names(directory: Path):
    return sorted(p.name for p in directory.iterdir())


# ---------- progress ----------

def test_progress_reports_all_phases_and_reaches_100_percent(tmp_path, folder):
    events = []
    locked = lock_folder(folder, PW, FAST, progress=lambda *e: events.append(e))
    phases = [e[0] for e in events]
    assert "encrypting" in phases and "verifying" in phases
    assert phases.index("encrypting") < phases.index("verifying")
    for phase in ("encrypting", "verifying"):
        last = [e for e in events if e[0] == phase][-1]
        assert last[1] == last[2]          # done == total

    events.clear()
    unlock_file(locked, PW, progress=lambda *e: events.append(e))
    assert events and all(e[0] == "decrypting" for e in events)
    assert events[-1][1] == events[-1][2]


def test_progress_values_never_exceed_total(tmp_path, folder):
    events = []
    lock_folder(folder, PW, FAST, progress=lambda *e: events.append(e))
    assert all(0 <= done <= total for _, done, total in events)


# ---------- cancel ----------

def test_cancel_while_encrypting_leaves_original_untouched(tmp_path, folder):
    before = snapshot(folder)

    def cancel(phase, done, total):
        if phase == "encrypting" and done > 0:
            raise Cancelled("stop")

    with pytest.raises(Cancelled):
        lock_folder(folder, PW, FAST, progress=cancel)
    assert snapshot(folder) == before
    assert names(tmp_path) == ["Docs"]          # no .locked, no temp files


def test_cancel_while_verifying_leaves_original_untouched(tmp_path, folder):
    before = snapshot(folder)

    def cancel(phase, done, total):
        if phase == "verifying" and done > 0:
            raise Cancelled("stop")

    with pytest.raises(Cancelled):
        lock_folder(folder, PW, FAST, progress=cancel)
    assert snapshot(folder) == before
    assert names(tmp_path) == ["Docs"]


def test_cancel_while_decrypting_keeps_locked_file_and_leaves_no_debris(tmp_path, folder):
    locked = lock_folder(folder, PW, FAST)
    size = locked.stat().st_size

    def cancel(phase, done, total):
        if done > 0:
            raise Cancelled("stop")

    with pytest.raises(Cancelled):
        unlock_file(locked, PW, progress=cancel)
    assert names(tmp_path) == ["Docs.locked"] and locked.stat().st_size == size


# ---------- anonymous names ----------

def test_anonymous_lock_hides_name_and_unlock_restores_it(tmp_path, folder):
    before = snapshot(folder)
    locked = lock_folder(folder, PW, FAST, anonymous=True)
    assert "Docs" not in locked.name
    assert locked.name.startswith("locked-") and locked.suffix == ".locked"
    assert names(tmp_path) == [locked.name]

    restored = unlock_file(locked, PW)
    assert restored.name == "Docs" and snapshot(restored) == before


def test_anonymous_names_are_different_each_time(tmp_path):
    seen = set()
    for i in range(3):
        f = tmp_path / f"d{i}"
        (f).mkdir()
        (f / "x.txt").write_text("x")
        seen.add(lock_folder(f, PW, FAST, anonymous=True).name)
    assert len(seen) == 3


# ---------- Windows-portable names ----------

@pytest.mark.parametrize("bad", ["CON", "nul.txt", "com1", "a:b", "what?", "trail.", "trail ", "x\x01y", "a|b"])
def test_non_portable_names_detected(bad):
    assert portability_problem(bad) is not None


@pytest.mark.parametrize("good", ["Docs", "नेपाली.txt", "with space & symbols!.txt", "a.b.c", ".hidden", "console.log"])
def test_portable_names_accepted(good):
    assert portability_problem(good) is None


def test_check_portable_names_walks_every_path_component():
    with pytest.raises(UnsupportedFolder):
        check_portable_names(["ok/fine.txt", "ok/AUX/inner.txt"])


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot create such names")
def test_lock_refuses_non_portable_name_and_changes_nothing(tmp_path, folder):
    (folder / "bad:name.txt").write_text("x")
    before = snapshot(folder)
    with pytest.raises(UnsupportedFolder):
        lock_folder(folder, PW, FAST)
    assert snapshot(folder) == before and names(tmp_path) == ["Docs"]


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot create such names")
def test_non_portable_names_allowed_when_asked(tmp_path, folder):
    (folder / "bad:name.txt").write_text("x")
    locked = lock_folder(folder, PW, FAST, portable_names=False)
    assert unlock_file(locked, PW, keep_locked=True).joinpath("bad:name.txt").read_text() == "x"


# ---------- unlock disk space ----------

def test_unlock_checks_free_space_first(tmp_path, folder, monkeypatch):
    locked = lock_folder(folder, PW, FAST)
    monkeypatch.setattr(vault, "_free_space", lambda p: 0)
    with pytest.raises(InsufficientSpace):
        unlock_file(locked, PW)
    assert names(tmp_path) == ["Docs.locked"]


# ---------- Ctrl+C is also a safe cancel ----------

def test_ctrl_c_while_locking_leaves_original_untouched(tmp_path, folder):
    before = snapshot(folder)

    def interrupt(phase, done, total):
        if phase == "encrypting" and done > 0:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        lock_folder(folder, PW, FAST, progress=interrupt)
    assert snapshot(folder) == before and names(tmp_path) == ["Docs"]
