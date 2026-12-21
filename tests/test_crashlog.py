import sys

import cloak
from cloak import crashlog


def raise_and_log(path):
    try:
        raise ValueError("boom")
    except ValueError:
        return crashlog.log_exception(*sys.exc_info(), path=path)


def test_writes_the_traceback(tmp_path):
    log = tmp_path / "sub" / "crash.log"
    assert raise_and_log(log) == log
    text = log.read_text(encoding="utf-8")
    assert "ValueError: boom" in text and "raise_and_log" in text


def test_appends_instead_of_overwriting(tmp_path):
    log = tmp_path / "crash.log"
    raise_and_log(log)
    raise_and_log(log)
    assert log.read_text(encoding="utf-8").count("ValueError: boom") == 2


def test_log_size_is_capped(tmp_path):
    log = tmp_path / "crash.log"
    log.write_text("x" * (crashlog.MAX_BYTES + 1), encoding="utf-8")
    raise_and_log(log)
    assert log.stat().st_size < crashlog.MAX_BYTES


def test_never_raises_when_the_log_cannot_be_written(tmp_path):
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    assert raise_and_log(blocker / "crash.log") is None     # parent is a file, not a folder


def test_logs_the_command_word_but_never_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["cloak", "lock", r"C:\Private\Secret Plans"])
    log = tmp_path / "crash.log"
    raise_and_log(log)
    text = log.read_text(encoding="utf-8")
    assert "lock" in text and "Secret Plans" not in text


def test_log_says_which_version_crashed(tmp_path):
    log = tmp_path / "crash.log"
    raise_and_log(log)
    assert cloak.__version__ in log.read_text(encoding="utf-8")
