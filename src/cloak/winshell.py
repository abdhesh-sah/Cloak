"""Windows Explorer integration: right-click 'Lock with Cloak' and double-click to unlock.

Everything is written under HKEY_CURRENT_USER\\Software\\Classes, so no admin rights
are needed and only the current user is affected.
"""

import ctypes
import sys
from pathlib import Path

from .errors import CloakError

if sys.platform == "win32":
    import winreg
    _HKCU = winreg.HKEY_CURRENT_USER
else:
    _HKCU = None

CLASSES = r"Software\Classes"
VERB_KEY = r"Directory\shell\CloakLock"
EXT = ".locked"
PROGID = "Cloak.LockedFolder"


class ShellError(CloakError):
    """Explorer integration could not be installed."""


def default_launcher() -> str:
    """The command prefix Explorer should run (quoted, ready to append arguments to)."""
    if getattr(sys, "frozen", False):          # packaged .exe
        return f'"{sys.executable}"'
    pythonw = Path(sys.executable).with_name("pythonw.exe")   # no console window
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" -m cloak.gui'


def default_icon() -> str | None:
    """Icon for the menu entry and for .locked files: the packaged program's own icon."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}",0'
    return None


def build_entries(launcher: str, icon: str | None = None) -> dict[str, dict[str, str]]:
    """registry subkey -> {value name: value}. The name "" is the key's (Default) value."""
    entries = {
        VERB_KEY: {"": "Lock with Cloak", "MultiSelectModel": "Single"},
        VERB_KEY + r"\command": {"": f'{launcher} lock "%1"'},
        EXT: {"": PROGID},
        PROGID: {"": "Locked folder (Cloak)"},
        PROGID + r"\shell": {"": "open"},
        PROGID + r"\shell\open": {"": "Unlock with Cloak"},
        PROGID + r"\shell\open\command": {"": f'{launcher} unlock "%1"'},
    }
    if icon:
        entries[VERB_KEY]["Icon"] = icon
        entries[PROGID + r"\DefaultIcon"] = {"": icon}
    return entries


def _read_default(subkey: str) -> str | None:
    try:
        with winreg.OpenKey(_HKCU, subkey) as key:
            return winreg.QueryValueEx(key, "")[0]
    except FileNotFoundError:
        return None


def _delete_tree(subkey: str) -> None:
    """Delete a registry key and everything below it (winreg can't do this itself)."""
    try:
        with winreg.OpenKey(_HKCU, subkey, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(f"{subkey}\\{child}")
    except FileNotFoundError:
        return
    winreg.DeleteKey(_HKCU, subkey)


def _notify_shell() -> None:
    """Tell Explorer that file associations changed, so icons and menus refresh."""
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    except (AttributeError, OSError):
        pass


def install(
    launcher: str | None = None,
    base: str = CLASSES,
    notify: bool = True,
    icon: str | None = None,
) -> None:
    if sys.platform != "win32":
        raise ShellError("Explorer integration only works on Windows")
    if launcher is None:
        launcher = default_launcher()
        icon = icon or default_icon()
    existing = _read_default(f"{base}\\{EXT}")
    if existing not in (None, "", PROGID):
        raise ShellError(
            f"The {EXT} extension is already registered to {existing!r}; not overwriting it."
        )
    for subkey, values in build_entries(launcher, icon).items():
        with winreg.CreateKeyEx(_HKCU, f"{base}\\{subkey}", 0, winreg.KEY_SET_VALUE) as key:
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    if notify:
        _notify_shell()


def uninstall(base: str = CLASSES, notify: bool = True) -> None:
    """Remove only what install() created. Safe to run when nothing is installed."""
    if sys.platform != "win32":
        return
    _delete_tree(f"{base}\\{VERB_KEY}")
    _delete_tree(f"{base}\\{PROGID}")
    if _read_default(f"{base}\\{EXT}") == PROGID:      # never remove someone else's association
        _delete_tree(f"{base}\\{EXT}")
    if notify:
        _notify_shell()


def status(base: str = CLASSES) -> dict[str, str | None]:
    return {
        "lock_command": _read_default(f"{base}\\{VERB_KEY}\\command"),
        "unlock_command": _read_default(f"{base}\\{PROGID}\\shell\\open\\command"),
    }