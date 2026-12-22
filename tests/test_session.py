# tests/test_session.py: open for editing, lock again: the safety rules of auto-relock
import os

import pytest

from cloak import vault
from cloak.errors import Cancelled, LockedFileChanged, SessionEnded
from cloak.kdf import KdfParams
from cloak.session import EditSession
from cloak.vault import PartialDelete, VerificationFailed, lock_folder, unlock_file
from tests.test_archive import make_tree, snapshot

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!
PW = "correct horse battery"


def names(directory):
    return sorted(p.name for p in directory.iterdir())


@pytest.fixture
def locked(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    return lock_folder(f, PW, FAST)


def relock(session):
    return session.relock(params=FAST)


def test_open_edit_relock_roundtrip(tmp_path, locked):
    session = EditSession.open(locked, PW)
    assert session.working == tmp_path / "Docs" and session.locked == locked
    assert names(tmp_path) == ["Docs", "Docs.locked"]            # the .locked file is KEPT while open

    (session.working / "edited.txt").write_text("my change")
    original = snapshot(session.working)
    assert relock(session) == locked
    assert session.ended and session.password == ""
    assert names(tmp_path) == ["Docs.locked", "Docs.locked.prev"]  # folder gone, old version kept

    out = tmp_path / "out"
    out.mkdir()
    assert snapshot(unlock_file(locked, PW, dest_parent=out, keep_locked=True)) == original


def test_the_previous_version_really_is_the_one_before_the_edit(tmp_path, locked):
    session = EditSession.open(locked, PW)
    before_edit = snapshot(session.working)
    (session.working / "edited.txt").write_text("my change")
    relock(session)
    out = tmp_path / "out"
    out.mkdir()
    prev = unlock_file(tmp_path / "Docs.locked.prev", PW, dest_parent=out, keep_locked=True)
    assert snapshot(prev) == before_edit


def test_wrong_password_opens_nothing(tmp_path, locked):
    from cloak.errors import WrongPasswordOrCorrupted
    with pytest.raises(WrongPasswordOrCorrupted):
        EditSession.open(locked, "wrong password here")
    assert names(tmp_path) == ["Docs.locked"]


def test_anonymous_files_go_back_to_the_same_random_name(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    locked = lock_folder(f, PW, FAST, anonymous=True)
    session = EditSession.open(locked, PW)
    assert session.working.name == "Docs"
    (session.working / "x.txt").write_text("x")
    assert relock(session) == locked
    assert names(tmp_path) == sorted([locked.name, locked.name + ".prev"])


def test_failed_relock_changes_nothing_and_can_be_retried(tmp_path, locked, monkeypatch):
    session = EditSession.open(locked, PW)
    (session.working / "edited.txt").write_text("my change")
    old_bytes, tree = locked.read_bytes(), snapshot(session.working)

    real_verify = vault._verify
    monkeypatch.setattr(vault, "_verify",
                        lambda *a, **k: (_ for _ in ()).throw(VerificationFailed("nope")))
    with pytest.raises(VerificationFailed):
        relock(session)
    assert locked.read_bytes() == old_bytes and snapshot(session.working) == tree
    assert names(tmp_path) == ["Docs", "Docs.locked"] and not session.ended

    monkeypatch.setattr(vault, "_verify", real_verify)           # the problem goes away...
    relock(session)                                              # ...and the retry just works
    assert names(tmp_path) == ["Docs.locked", "Docs.locked.prev"]


def test_cancelled_relock_can_be_retried(tmp_path, locked):
    session = EditSession.open(locked, PW)

    def stop(phase, done, total):
        raise Cancelled("stop")

    with pytest.raises(Cancelled):
        session.relock(progress=stop, params=FAST)
    assert not session.ended and names(tmp_path) == ["Docs", "Docs.locked"]


def test_changed_locked_file_is_never_overwritten(tmp_path, locked):
    session = EditSession.open(locked, PW)
    (session.working / "edited.txt").write_text("my change")
    locked.write_bytes(locked.read_bytes() + b"\0")             # something else touched it
    tampered = locked.read_bytes()
    with pytest.raises(LockedFileChanged):
        relock(session)
    assert locked.read_bytes() == tampered
    assert (session.working / "edited.txt").exists() and names(tmp_path) == ["Docs", "Docs.locked"]


def test_replaced_locked_file_is_detected_too(tmp_path, locked):
    session = EditSession.open(locked, PW)
    other = tmp_path / "other"
    other.write_bytes(b"x" * 10)
    os.replace(other, locked)
    with pytest.raises(LockedFileChanged):
        relock(session)


def test_after_a_partial_delete_the_session_is_over_and_cannot_lock_again(tmp_path, locked, monkeypatch):
    """The saved file is complete. Locking the leftover (maybe partial) folder again would
    overwrite it, and a second time would even destroy the .prev copy. So: never again."""
    session = EditSession.open(locked, PW)
    (session.working / "edited.txt").write_text("my change")
    complete = snapshot(session.working)

    def half_delete(path):
        (path / "edited.txt").unlink()                           # some files go, then it fails
        raise PermissionError("in use by another program")

    monkeypatch.setattr(vault, "_remove_tree", half_delete)
    with pytest.raises(PartialDelete):
        relock(session)
    assert session.ended

    saved = locked.read_bytes()
    with pytest.raises(SessionEnded):
        relock(session)
    assert locked.read_bytes() == saved                          # untouched by the refused retry

    out = tmp_path / "out"
    out.mkdir()
    assert snapshot(unlock_file(locked, PW, dest_parent=out, keep_locked=True)) == complete


def test_opening_when_the_folder_already_exists_refuses(tmp_path, locked):
    (tmp_path / "Docs").mkdir()
    (tmp_path / "Docs" / "mine.txt").write_text("keep me")
    from cloak.vault import TargetExists
    with pytest.raises(TargetExists):
        EditSession.open(locked, PW)
    assert (tmp_path / "Docs" / "mine.txt").read_text() == "keep me"
