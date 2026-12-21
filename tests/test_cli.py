# tests/test_cli.py
import pytest

from cloak import cli
from tests.test_archive import make_tree, snapshot

GOOD = "correct horse battery"


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Docs"
    make_tree(f)
    return f


def answers(monkeypatch, *values):
    it = iter(values)
    monkeypatch.setattr(cli, "_ask", lambda prompt="": next(it))


def names(directory):
    return sorted(p.name for p in directory.iterdir())


def test_lock_then_unlock(tmp_path, folder, monkeypatch):
    before = snapshot(folder)
    answers(monkeypatch, GOOD, GOOD)
    assert cli.main(["lock", str(folder), "--yes"]) == 0
    assert names(tmp_path) == ["Docs.locked"]

    answers(monkeypatch, GOOD)
    assert cli.main(["unlock", str(tmp_path / "Docs.locked")]) == 0
    assert snapshot(folder) == before and names(tmp_path) == ["Docs"]


def test_weak_password_is_rejected_then_good_one_accepted(tmp_path, folder, monkeypatch):
    answers(monkeypatch, "abc", GOOD, GOOD)
    assert cli.main(["lock", str(folder), "--yes"]) == 0


def test_mismatched_repeat_is_retried(tmp_path, folder, monkeypatch):
    answers(monkeypatch, GOOD, "something else entirely", GOOD, GOOD)
    assert cli.main(["lock", str(folder), "--yes"]) == 0


def test_gives_up_after_repeated_weak_passwords(tmp_path, folder, monkeypatch):
    before = snapshot(folder)
    answers(monkeypatch, "a", "b", "c")
    assert cli.main(["lock", str(folder), "--yes"]) == 2
    assert snapshot(folder) == before and names(tmp_path) == ["Docs"]


def test_declining_confirmation_changes_nothing(tmp_path, folder, monkeypatch):
    before = snapshot(folder)
    monkeypatch.setattr(cli, "_input", lambda prompt="": "no")
    answers(monkeypatch)  # any password prompt would raise StopIteration
    assert cli.main(["lock", str(folder)]) == 2
    assert snapshot(folder) == before


def test_three_wrong_passwords_then_stop(tmp_path, folder, monkeypatch):
    answers(monkeypatch, GOOD, GOOD)
    cli.main(["lock", str(folder), "--yes"])
    locked = tmp_path / "Docs.locked"
    original = locked.read_bytes()

    answers(monkeypatch, "wrong one", "wrong two", "wrong three")
    assert cli.main(["unlock", str(locked)]) == 1
    assert locked.read_bytes() == original and names(tmp_path) == ["Docs.locked"]


def test_second_attempt_succeeds(tmp_path, folder, monkeypatch):
    answers(monkeypatch, GOOD, GOOD)
    cli.main(["lock", str(folder), "--yes"])
    answers(monkeypatch, "wrong", GOOD)
    assert cli.main(["unlock", str(tmp_path / "Docs.locked")]) == 0


def test_missing_paths_give_clean_errors(tmp_path):
    assert cli.main(["lock", str(tmp_path / "nope"), "--yes"]) == 1
    assert cli.main(["unlock", str(tmp_path / "nope.locked")]) == 1

def test_anonymous_flag_hides_folder_name(tmp_path, folder, monkeypatch):
    answers(monkeypatch, GOOD, GOOD)
    assert cli.main(["lock", str(folder), "--yes", "--anonymous"]) == 0
    (locked,) = list(tmp_path.iterdir())
    assert "Docs" not in locked.name and locked.suffix == ".locked"


def test_third_wrong_password_ends_with_a_friendly_message(tmp_path, folder, monkeypatch, capsys):
    answers(monkeypatch, GOOD, GOOD)
    assert cli.main(["lock", str(folder), "--yes"]) == 0
    answers(monkeypatch, "wrong-1", "wrong-2", "wrong-3")
    assert cli.main(["unlock", str(tmp_path / "Docs.locked")]) == 1
    assert "No attempts left" in capsys.readouterr().err
    assert (tmp_path / "Docs.locked").exists()


def test_ctrl_c_is_reported_as_cancelled(tmp_path, folder, monkeypatch, capsys):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    answers(monkeypatch, GOOD, GOOD)
    monkeypatch.setattr(cli, "lock_folder", interrupted)
    assert cli.main(["lock", str(folder), "--yes"]) == 130
    assert "Cancelled" in capsys.readouterr().err
