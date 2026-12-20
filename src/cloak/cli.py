"""Command-line interface: `cloak lock <folder>` / `cloak unlock <file>`."""

import argparse
import getpass
import sys
from pathlib import Path

from .cipher import CloakError, WrongPasswordOrCorrupted
from .policy import check_password_strength
from .vault import PartialDelete, lock_folder, unlock_file

MAX_ATTEMPTS = 3

# Indirection so tests can supply passwords without a real terminal.
_ask = getpass.getpass
_input = input


def _say(message: str) -> None:
    print(message, file=sys.stderr)


def _new_password() -> str | None:
    for _ in range(MAX_ATTEMPTS):
        password = _ask("New password: ")
        problem = check_password_strength(password)
        if problem:
            _say(problem)
            continue
        if _ask("Repeat password: ") != password:
            _say("Passwords do not match.")
            continue
        return password
    return None


def _cmd_lock(args) -> int:
    folder = Path(args.folder)
    if not folder.is_dir():
        _say(f"Error: not a folder: {folder}")
        return 1
    if not args.yes:
        _say(f"About to lock: {folder.resolve()}")
        _say("If you forget the password, the files cannot be recovered. By anyone. Ever.")
        if _input("Type 'yes' to continue: ").strip().lower() != "yes":
            _say("Cancelled. Nothing was changed.")
            return 2
    password = _new_password()
    if password is None:
        _say("Too many failed attempts. Nothing was changed.")
        return 2
    _say("Locking (encrypting, then verifying the result)...")
    locked = lock_folder(folder, password)
    print(f"Locked: {locked}")
    return 0


def _cmd_unlock(args) -> int:
    locked = Path(args.file)
    if not locked.is_file():
        _say(f"Error: not a file: {locked}")
        return 1
    for attempt in range(1, MAX_ATTEMPTS + 1):
        password = _ask("Password: ")
        try:
            target = unlock_file(
                locked, password, dest_parent=args.dest, keep_locked=args.keep_locked
            )
        except WrongPasswordOrCorrupted:
            remaining = MAX_ATTEMPTS - attempt
            if remaining == 0:
                raise
            _say(f"Wrong password, or the file is damaged. {remaining} attempt(s) left.")
            continue
        print(f"Unlocked: {target}")
        return 0
    return 1  # not reached


def _cmd_install_shell(args) -> int:
    from . import winshell
    winshell.install()
    print("Installed: right-click a folder -> 'Lock with Cloak'; double-click a .locked file to unlock it.")
    _say("On Windows 11 the entry is under 'Show more options' (or press Shift+F10 on the folder).")
    return 0


def _cmd_uninstall_shell(args) -> int:
    from . import winshell
    winshell.uninstall()
    print("Removed the Explorer integration.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cloak", description="Lock folders with a password.")
    sub = parser.add_subparsers(dest="command", required=True)

    lock = sub.add_parser("lock", help="encrypt a folder into <folder>.locked")
    lock.add_argument("folder")
    lock.add_argument("--yes", action="store_true", help="skip the confirmation question")

    unlock = sub.add_parser("unlock", help="restore a folder from a .locked file")
    unlock.add_argument("file")
    unlock.add_argument("--dest", help="restore into this directory instead of next to the file")
    unlock.add_argument("--keep-locked", action="store_true",
                        help="do not delete the .locked file afterwards")

    sub.add_parser("install-shell",
                   help="add 'Lock with Cloak' to the right-click menu and open .locked files with Cloak")
    sub.add_parser("uninstall-shell", help="remove the Explorer integration")

    handlers = {
        "lock": _cmd_lock,
        "unlock": _cmd_unlock,
        "install-shell": _cmd_install_shell,
        "uninstall-shell": _cmd_uninstall_shell,
    }

    args = parser.parse_args(argv)
    try:
        return handlers[args.command](args)
    except PartialDelete as e:
        _say(f"Warning: {e}")
        return 3
    except KeyboardInterrupt:
        _say("\nCancelled.")
        return 130
    except (CloakError, ValueError, OSError) as e:
        _say(f"Error: {e}")
        return 1