# tests/test_cli_edit.py: `cloak edit` and `cloak lock --replace`
import pytest

from cloak import cli
from cloak.kdf import KdfParams
from cloak.vault import lock_folder, unlock_file
from tests.test_archive import make_tree

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!
PW = "correct horse battery"


def names(directory):
    return sorted(p.name for p in directory.iterdir())


@pytest.fixture
def locked(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    return lock_folder(f, PW, FAST)


def passwords(monkeypatch, *values):
    it = iter(values)
    monkeypatch.setattr(cli, "_ask", lambda prompt="": next(it))


def test_edit_changes_are_saved_and_the_folder_is_locked_again(tmp_path, locked, monkeypatch):
    passwords(monkeypatch, PW)

    def work_on_it(timer):
        (tmp_path / "Docs" / "written-while-open.txt").write_text("hello")
        return "enter"

    monkeypatch.setattr(cli, "_wait_until_done", work_on_it)
    assert cli.main(["edit", str(locked)]) == 0
    assert names(tmp_path) == ["Docs.locked", "Docs.locked.prev"]

    out = tmp_path / "out"
    out.mkdir()
    restored = unlock_file(locked, PW, dest_parent=out, keep_locked=True)
    assert (restored / "written-while-open.txt").read_text() == "hello"
    # (that the .prev file holds the version from before the edit is checked in test_session.py)


def test_edit_with_wrong_passwords_gives_up_and_changes_nothing(tmp_path, locked, monkeypatch):
    before = locked.read_bytes()
    passwords(monkeypatch, "wrong one", "wrong two", "wrong three")
    monkeypatch.setattr(cli, "_wait_until_done", lambda timer: pytest.fail("must not open"))
    assert cli.main(["edit", str(locked)]) == 1
    assert locked.read_bytes() == before and names(tmp_path) == ["Docs.locked"]


def test_edit_failure_leaves_the_folder_and_says_how_to_recover(tmp_path, locked, monkeypatch, capsys):
    from cloak import vault
    from cloak.vault import VerificationFailed

    passwords(monkeypatch, PW)
    monkeypatch.setattr(cli, "_wait_until_done", lambda timer: "enter")
    monkeypatch.setattr(vault, "_verify",
                        lambda *a, **k: (_ for _ in ()).throw(VerificationFailed("nope")))
    before = locked.read_bytes()
    assert cli.main(["edit", str(locked)]) == 1
    err = capsys.readouterr().err
    assert "still unlocked" in err and "--replace" in err
    assert locked.read_bytes() == before and names(tmp_path) == ["Docs", "Docs.locked"]


def test_edit_rejects_a_silly_idle_time(tmp_path, locked):
    with pytest.raises(SystemExit):
        cli.main(["edit", str(locked), "--idle-minutes", "0"])


def test_lock_replace_updates_an_existing_file(tmp_path, locked, monkeypatch):
    folder = tmp_path / "Docs"
    out = tmp_path / "out"
    out.mkdir()
    unlock_file(locked, PW, dest_parent=tmp_path, keep_locked=True)     # folder is back, file kept
    (folder / "later.txt").write_text("x")
    passwords(monkeypatch, PW, PW)
    assert cli.main(["lock", str(folder), "--yes", "--replace"]) == 0
    assert names(tmp_path) == ["Docs.locked", "Docs.locked.prev", "out"]
    assert (unlock_file(locked, PW, dest_parent=out, keep_locked=True) / "later.txt").exists()
