import sys

import pytest

from cloak import winshell
from cloak.winshell import EXT, PROGID, VERB_KEY, ShellError, build_entries

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

BASE = r"Software\CloakTest-Classes"          # a throwaway key, never your real menu
LAUNCHER = r'"C:\Program Files\Cloak\cloak.exe"'


def read(base, subkey, name=""):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{base}\\{subkey}") as key:
        return winreg.QueryValueEx(key, name)[0]


def exists(base, subkey):
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{base}\\{subkey}"))
        return True
    except FileNotFoundError:
        return False


@pytest.fixture
def base():
    winshell._delete_tree(BASE)
    yield BASE
    winshell._delete_tree(BASE)


def test_commands_quote_the_path_placeholder():
    entries = build_entries(LAUNCHER)
    assert entries[VERB_KEY + r"\command"][""] == LAUNCHER + ' lock "%1"'
    assert entries[PROGID + r"\shell\open\command"][""] == LAUNCHER + ' unlock "%1"'


def test_menu_entry_only_for_single_selection():
    assert build_entries(LAUNCHER)[VERB_KEY]["MultiSelectModel"] == "Single"


def test_install_writes_everything(base):
    winshell.install(LAUNCHER, base=base, notify=False)
    assert read(base, VERB_KEY) == "Lock with Cloak"
    assert read(base, VERB_KEY + r"\command") == LAUNCHER + ' lock "%1"'
    assert read(base, EXT) == PROGID
    assert read(base, PROGID + r"\shell\open\command") == LAUNCHER + ' unlock "%1"'
    status = winshell.status(base)
    assert status["lock_command"].endswith('lock "%1"')
    assert status["unlock_command"].endswith('unlock "%1"')


def test_install_twice_is_fine(base):
    winshell.install(LAUNCHER, base=base, notify=False)
    winshell.install(LAUNCHER, base=base, notify=False)
    assert read(base, EXT) == PROGID


def test_reinstall_updates_the_launcher(base):
    winshell.install(r'"C:\old\cloak.exe"', base=base, notify=False)
    winshell.install(LAUNCHER, base=base, notify=False)
    assert read(base, VERB_KEY + r"\command").startswith(LAUNCHER)


def test_uninstall_removes_everything(base):
    winshell.install(LAUNCHER, base=base, notify=False)
    winshell.uninstall(base=base, notify=False)
    for key in (VERB_KEY, VERB_KEY + r"\command", EXT, PROGID, PROGID + r"\shell\open\command"):
        assert not exists(base, key)
    assert winshell.status(base) == {"lock_command": None, "unlock_command": None}


def test_uninstall_when_nothing_is_installed(base):
    winshell.uninstall(base=base, notify=False)    # must not raise


def test_refuses_to_take_over_someone_elses_extension(base):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, f"{base}\\{EXT}") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "OtherApp.File")
    with pytest.raises(ShellError):
        winshell.install(LAUNCHER, base=base, notify=False)
    assert read(base, EXT) == "OtherApp.File"
    assert not exists(base, VERB_KEY)              # nothing half-installed


def test_uninstall_leaves_someone_elses_extension_alone(base):
    import winreg
    winshell.install(LAUNCHER, base=base, notify=False)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{base}\\{EXT}", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "OtherApp.File")
    winshell.uninstall(base=base, notify=False)
    assert read(base, EXT) == "OtherApp.File"
    assert not exists(base, VERB_KEY)


def test_default_launcher_for_development():
    launcher = winshell.default_launcher()
    assert launcher.startswith('"') and "-m cloak.gui" in launcher


def test_default_launcher_when_packaged(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\Cloak\cloak.exe")
    assert winshell.default_launcher() == r'"C:\Apps\Cloak\cloak.exe"'


ICON = r'"C:\Apps\Cloak\Cloak.exe",0'


def test_icon_is_optional_and_added_when_given():
    assert "Icon" not in build_entries(LAUNCHER)[VERB_KEY]
    entries = build_entries(LAUNCHER, icon=ICON)
    assert entries[VERB_KEY]["Icon"] == ICON
    assert entries[PROGID + r"\DefaultIcon"][""] == ICON


def test_install_writes_the_icon(base):
    winshell.install(LAUNCHER, base=base, notify=False, icon=ICON)
    assert read(base, VERB_KEY, "Icon") == ICON
    assert read(base, PROGID + r"\DefaultIcon") == ICON
    winshell.uninstall(base=base, notify=False)
    assert not exists(base, PROGID + r"\DefaultIcon")


def test_default_icon_only_when_packaged(monkeypatch):
    assert winshell.default_icon() is None
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\Cloak\Cloak.exe")
    assert winshell.default_icon() == ICON
