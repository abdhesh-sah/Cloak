"""Command-line interface: `cloak lock <folder>` / `cloak unlock <file>` / `cloak edit <file>`."""

import argparse
import getpass
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .errors import CloakError, WrongPasswordOrCorrupted
from .idle import IdleTimer
from .policy import check_password_strength
from .session import EditSession
from .vault import PartialDelete, lock_folder, unlock_file

MAX_ATTEMPTS = 3

# Indirection so tests can supply passwords without a real terminal.
_ask = getpass.getpass
_input = input


def _say(message: str) -> None:
    print(message, file=sys.stderr)


def _progress_printer():
    """A progress callback that draws one updating line, or None if stderr is not a terminal."""
    if not sys.stderr.isatty():
        return None
    labels = {"encrypting": "Encrypting", "verifying": "Verifying", "decrypting": "Decrypting"}
    state = {"phase": None}

    def show(phase: str, done: int, total: int) -> None:
        if phase != state["phase"] and state["phase"] is not None:
            sys.stderr.write("\n")
        state["phase"] = phase
        pct = int(100 * done / total) if total else 0
        sys.stderr.write(f"\r{labels.get(phase, phase)}... {pct:3d}%")
        sys.stderr.flush()

    return show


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
    progress = _progress_printer()
    try:
        locked = lock_folder(
            folder, password,
            progress=progress,
            anonymous=args.anonymous,
            keep_original=args.keep_original,
            replace=args.replace,
            portable_names=not args.allow_nonportable_names,
        )
    finally:
        if progress:
            _say("")
    print(f"Locked: {locked}")
    if args.keep_original:
        _say("Your original folder was kept. Delete it yourself once you have checked the locked copy.")
    if args.replace:
        _say("If this replaced an existing .locked file, the old version is kept as <name>.locked.prev.")
    return 0


def _cmd_unlock(args) -> int:
    locked = Path(args.file)
    if not locked.is_file():
        _say(f"Error: not a file: {locked}")
        return 1
    for attempt in range(1, MAX_ATTEMPTS + 1):
        password = _ask("Password: ")
        progress = _progress_printer()
        try:
            target = unlock_file(
                locked, password, dest_parent=args.dest, keep_locked=args.keep_locked,
                progress=progress,
            )
        except WrongPasswordOrCorrupted:
            if progress:
                _say("")
            remaining = MAX_ATTEMPTS - attempt
            if remaining == 0:
                _say("Wrong password, or the file is damaged. No attempts left.")
                return 1
            _say(f"Wrong password, or the file is damaged. {remaining} attempt(s) left.")
            continue
        if progress:
            _say("")
        print(f"Unlocked: {target}")
        return 0
    return 1  # not reached


def _wait_until_done(timer: IdleTimer, poll: float = 1.0) -> str:
    """Block until Enter is pressed (returns "enter") or the idle timer runs out ("idle")."""
    pressed = threading.Event()

    def waiter() -> None:
        try:
            _input("")
        except EOFError:
            return              # no terminal input at all: rely on the idle timer alone
        pressed.set()

    threading.Thread(target=waiter, daemon=True).start()
    while not pressed.is_set():
        if timer.expired():
            return "idle"
        time.sleep(poll)
    return "enter"


def _cmd_edit(args) -> int:
    locked = Path(args.file)
    if not locked.is_file():
        _say(f"Error: not a file: {locked}")
        return 1
    session = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        password = _ask("Password: ")
        progress = _progress_printer()
        try:
            session = EditSession.open(locked, password, progress=progress,
                                       keep_previous=not args.no_backup)
        except WrongPasswordOrCorrupted:
            if progress:
                _say("")
            remaining = MAX_ATTEMPTS - attempt
            if remaining == 0:
                _say("Wrong password, or the file is damaged. No attempts left.")
                return 1
            _say(f"Wrong password, or the file is damaged. {remaining} attempt(s) left.")
            continue
        if progress:
            _say("")
        break
    if session is None:
        return 1

    print(f"Unlocked for editing: {session.working}")
    _say(f"It will be locked again when you press Enter, or after {args.idle_minutes} minutes "
         "without keyboard or mouse activity. Ctrl+C also locks it.")
    try:
        _wait_until_done(IdleTimer(args.idle_minutes * 60))
    except KeyboardInterrupt:
        pass                    # Ctrl+C means "lock now"

    _say("Locking again (encrypting, then verifying the result)...")
    progress = _progress_printer()
    try:
        result = session.relock(progress=progress)
    except BaseException:
        if progress:
            _say("")
        if session.ended:
            _say("Your changes ARE saved in the .locked file; only the leftover folder remains.")
        else:
            _say(f"Your folder is still unlocked at {session.working}.")
            _say(f"Fix the problem, then run: cloak lock \"{session.working}\" --replace")
        raise
    if progress:
        _say("")
    print(f"Locked again: {result}")
    return 0


def _cmd_install_shell(args) -> int:
    from . import winshell
    winshell.install()
    print("Installed: right-click a folder -> 'Lock with Cloak'; double-click a .locked file to unlock it.")
    _say(f"The menu runs: {winshell.default_launcher()}")
    if sys.prefix != sys.base_prefix:
        _say("This is tied to the current virtual environment. If you move or delete it, "
             "run 'cloak install-shell' again from the new location.")
    _say("On Windows 11 the entry is under 'Show more options' (or press Shift+F10 on the folder).")
    return 0


def _cmd_uninstall_shell(args) -> int:
    from . import winshell
    winshell.uninstall()
    print("Removed the Explorer integration.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cloak", description="Lock folders with a password.")
    parser.add_argument("--version", action="version", version=f"cloak {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    lock = sub.add_parser("lock", help="encrypt a folder into <folder>.locked")
    lock.add_argument("folder")
    lock.add_argument("--yes", action="store_true", help="skip the confirmation question")
    lock.add_argument("--keep-original", action="store_true",
                      help="keep the original folder (a safe first test run: nothing is deleted)")
    lock.add_argument("--replace", action="store_true",
                      help="update an existing .locked file with the folder's current contents "
                           "(the old version is kept as <name>.locked.prev)")
    lock.add_argument("--anonymous", action="store_true",
                      help="use a random file name so it does not reveal the folder name")
    lock.add_argument("--allow-nonportable-names", action="store_true",
                      help="allow file names that Windows cannot create (only unlock on this system)")

    unlock = sub.add_parser("unlock", help="restore a folder from a .locked file")
    unlock.add_argument("file")
    unlock.add_argument("--dest", help="restore into this directory instead of next to the file")
    unlock.add_argument("--keep-locked", action="store_true",
                        help="do not delete the .locked file afterwards")

    edit = sub.add_parser(
        "edit",
        help="unlock a folder to work on it, then lock it again (on Enter, Ctrl+C or when you walk away)")
    edit.add_argument("file")
    edit.add_argument("--idle-minutes", type=int, default=10,
                      help="lock again after this many minutes without keyboard or mouse input (default 10)")
    edit.add_argument("--no-backup", action="store_true",
                      help="do not keep the previous version as <name>.locked.prev")

    sub.add_parser("install-shell",
                   help="add 'Lock with Cloak' to the right-click menu and open .locked files with Cloak")
    sub.add_parser("uninstall-shell", help="remove the Explorer integration")

    handlers = {
        "lock": _cmd_lock,
        "unlock": _cmd_unlock,
        "edit": _cmd_edit,
        "install-shell": _cmd_install_shell,
        "uninstall-shell": _cmd_uninstall_shell,
    }

    args = parser.parse_args(argv)
    if args.command == "edit" and args.idle_minutes < 1:
        parser.error("--idle-minutes must be at least 1")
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