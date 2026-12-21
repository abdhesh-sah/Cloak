from pathlib import Path

from cloak.uilogic import detach_from_folder


def test_working_directory_leaves_the_folder(tmp_path, monkeypatch):
    victim = tmp_path / "about-to-be-locked"
    victim.mkdir()
    monkeypatch.chdir(victim)
    detach_from_folder()
    assert Path.cwd().resolve() != victim.resolve()
