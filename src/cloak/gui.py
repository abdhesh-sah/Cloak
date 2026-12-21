"""Tkinter GUI: password dialogs and a progress window with a Cancel button.

Usage:  cloak-gui                      (home screen)
        cloak-gui lock <folder>        (what the right-click menu calls)
        cloak-gui unlock <file>

All logic that does not need widgets lives in uilogic.py (unit-tested without Tk).
"""

import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__, crashlog, winshell
from .errors import Cancelled, CloakError, WrongPasswordOrCorrupted
from .uilogic import (
    BackgroundTask,
    ProgressState,
    describe_error,
    detach_from_folder,
    lock_form_state,
)
from .vault import PartialDelete, lock_folder, unlock_file

__all__ = ["App", "BackgroundTask", "describe_error", "main"]

HEADING = ("Segoe UI", 12, "bold")
ERROR_COLOR = "#b00020"


def _log_if_unexpected(exc: BaseException) -> None:
    """Handled errors (wrong password, disk full, ...) are not bugs. Anything else is logged."""
    if not isinstance(exc, (CloakError, PermissionError)):
        crashlog.log_exception(type(exc), exc, exc.__traceback__)


# ---------- the windows ----------

def _open_in_explorer(path: Path) -> None:
    try:
        os.startfile(path)  # Windows only
    except (AttributeError, OSError):
        pass


class App(tk.Tk):
    def __init__(self, mode: str | None, target: Path | None):
        super().__init__()
        self.title(f"Cloak {__version__}")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Return>", self._on_return)
        self._mode = mode
        self._target = target
        self._frame: ttk.Frame | None = None
        self._primary: ttk.Button | None = None   # button that Enter should press
        self._busy = False
        self._kept_original = False
        self._task: BackgroundTask | None = None

        if mode == "lock":
            self._show_lock_form()
        elif mode == "unlock":
            self._show_unlock_form()
        else:
            self._show_home()

        # come to the front when launched from the right-click menu
        self.lift()
        self.attributes("-topmost", True)
        self.after(300, lambda: self.attributes("-topmost", False))

    # --- plumbing ---

    def _swap(self) -> ttk.Frame:
        if self._frame is not None:
            self._frame.destroy()
        self._frame = ttk.Frame(self, padding=20)
        self._frame.pack(fill="both", expand=True)
        return self._frame

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 3
        self.geometry(f"+{x}+{y}")

    def _on_return(self, _event) -> None:
        if self._primary is not None and str(self._primary["state"]) == "normal":
            self._primary.invoke()

    def _on_close(self) -> None:
        if self._busy:
            messagebox.showinfo(
                "Please wait",
                "Cloak is still working. Use the Cancel button to stop safely.",
                parent=self,
            )
            return
        self.destroy()

    def report_callback_exception(self, exc_type, exc, tb) -> None:
        """Tk calls this when any callback raises. Log it and tell the user, instead of dying silently."""
        path = crashlog.log_exception(exc_type, exc, tb)
        where = f"\n\nDetails were saved to:\n{path}" if path else ""
        try:
            messagebox.showerror(
                "Cloak hit a problem",
                f"Something unexpected went wrong ({exc_type.__name__}).{where}",
                parent=self,
            )
        finally:
            self.destroy()

    def _toggle_show(self) -> None:
        char = "" if self._show.get() else "•"
        for entry in self._entries:
            entry.configure(show=char)

    # --- home ---

    def _show_home(self) -> None:
        f = self._swap()
        self._primary = None
        ttk.Label(f, text="Cloak", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(f, text=f"version {__version__}", foreground="#666666").pack(anchor="w")
        ttk.Label(f, text="Lock a folder with a password, or unlock one.").pack(
            anchor="w", pady=(4, 16)
        )
        ttk.Button(f, text="Lock a folder…", command=self._pick_folder).pack(fill="x", pady=2)
        ttk.Button(f, text="Unlock a .locked file…", command=self._pick_file).pack(fill="x", pady=2)
        self._center()

    def _pick_folder(self) -> None:
        chosen = filedialog.askdirectory(parent=self, title="Choose the folder to lock", mustexist=True)
        if chosen:
            self._mode, self._target = "lock", Path(chosen)
            self._show_lock_form()

    def _pick_file(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self, title="Choose the file to unlock",
            filetypes=[("Locked folder", "*.locked"), ("All files", "*.*")],
        )
        if chosen:
            self._mode, self._target = "unlock", Path(chosen)
            self._show_unlock_form()

    # --- lock ---

    def _show_lock_form(self) -> None:
        f = self._swap()
        self.title(f"Cloak {__version__} - Lock folder")
        self._pw, self._pw2 = tk.StringVar(), tk.StringVar()
        self._show, self._understood, self._msg = tk.BooleanVar(), tk.BooleanVar(), tk.StringVar()
        self._anon = tk.BooleanVar()

        ttk.Label(f, text=f"Lock “{self._target.name}”", font=HEADING).pack(anchor="w", pady=(0, 10))
        ttk.Label(f, text="Password").pack(anchor="w")
        e1 = ttk.Entry(f, textvariable=self._pw, show="•", width=42)
        e1.pack(fill="x")
        ttk.Label(f, text="Repeat password").pack(anchor="w", pady=(8, 0))
        e2 = ttk.Entry(f, textvariable=self._pw2, show="•", width=42)
        e2.pack(fill="x")
        self._entries = [e1, e2]
        ttk.Checkbutton(f, text="Show password", variable=self._show,
                        command=self._toggle_show).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(f, text="Hide the folder name (use a random file name)",
                        variable=self._anon).pack(anchor="w")
        self._keep_orig = tk.BooleanVar()
        ttk.Checkbutton(f, text="Keep the original folder (a safe test run: nothing is deleted)",
                        variable=self._keep_orig).pack(anchor="w")
        ttk.Label(f, textvariable=self._msg, wraplength=360,
                  foreground=ERROR_COLOR).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(f, text="I understand a forgotten password cannot be recovered",
                        variable=self._understood, command=self._validate).pack(anchor="w", pady=(6, 12))

        buttons = ttk.Frame(f)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        self._go = ttk.Button(buttons, text="Lock", state="disabled", command=self._start_lock)
        self._go.pack(side="right", padx=(0, 8))
        self._primary = self._go

        self._pw.trace_add("write", lambda *_: self._validate())
        self._pw2.trace_add("write", lambda *_: self._validate())
        self._validate()
        self._center()
        e1.focus_set()

    def _validate(self) -> None:
        message, ok = lock_form_state(self._pw.get(), self._pw2.get(), self._understood.get())
        self._msg.set(message)
        self._go.configure(state="normal" if ok else "disabled")

    def _start_lock(self) -> None:
        target, password, anonymous = self._target, self._pw.get(), self._anon.get()
        keep_original = self._keep_orig.get()
        self._kept_original = keep_original
        self._begin(
            f"Locking “{target.name}”…",
            "Encrypting and verifying. Please keep this window open.",
            lambda progress: lock_folder(
                target, password, progress=progress, anonymous=anonymous, keep_original=keep_original
            ),
            self._after_lock,
        )

    def _after_lock(self, status: str, value) -> None:
        if status == "ok":
            kept = (
                "\n\nYour original folder was kept. Delete it yourself once you have checked "
                "the locked copy."
                if self._kept_original else ""
            )
            messagebox.showinfo("Locked", f"Your folder is locked:\n{value}{kept}", parent=self)
            self.destroy()
            return
        if isinstance(value, Cancelled):
            messagebox.showinfo("Cancelled", "Cancelled. Nothing was changed.", parent=self)
            self.destroy()
            return
        _log_if_unexpected(value)
        title, message = describe_error(value)
        show = messagebox.showwarning if isinstance(value, PartialDelete) else messagebox.showerror
        show(title, message, parent=self)
        self.destroy()

    # --- unlock ---

    def _show_unlock_form(self, notice: str = "") -> None:
        f = self._swap()
        self.title(f"Cloak {__version__} - Unlock folder")
        self._pw, self._show, self._keep = tk.StringVar(), tk.BooleanVar(), tk.BooleanVar()
        self._msg = tk.StringVar(value=notice)

        ttk.Label(f, text=f"Unlock “{self._target.name}”", font=HEADING).pack(anchor="w", pady=(0, 10))
        ttk.Label(f, text="Password").pack(anchor="w")
        e1 = ttk.Entry(f, textvariable=self._pw, show="•", width=42)
        e1.pack(fill="x")
        self._entries = [e1]
        ttk.Checkbutton(f, text="Show password", variable=self._show,
                        command=self._toggle_show).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(f, text="Keep the .locked file after unlocking",
                        variable=self._keep).pack(anchor="w")
        ttk.Label(f, textvariable=self._msg, wraplength=360,
                  foreground=ERROR_COLOR).pack(anchor="w", pady=(6, 12))

        buttons = ttk.Frame(f)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")
        self._go = ttk.Button(buttons, text="Unlock", state="disabled", command=self._start_unlock)
        self._go.pack(side="right", padx=(0, 8))
        self._primary = self._go

        self._pw.trace_add(
            "write", lambda *_: self._go.configure(state="normal" if self._pw.get() else "disabled")
        )
        self._center()
        e1.focus_set()

    def _start_unlock(self) -> None:
        target, password, keep = self._target, self._pw.get(), self._keep.get()
        self._begin(
            f"Unlocking “{target.name}”…",
            "Decrypting and verifying. Please keep this window open.",
            lambda progress: unlock_file(target, password, keep_locked=keep, progress=progress),
            self._after_unlock,
        )

    def _after_unlock(self, status: str, value) -> None:
        if status == "ok":
            _open_in_explorer(value)
            self.destroy()
            return
        if isinstance(value, Cancelled):
            self.destroy()
            return
        _log_if_unexpected(value)
        title, message = describe_error(value)
        if isinstance(value, WrongPasswordOrCorrupted):
            self._show_unlock_form(notice=message)       # stay open; try again
            return
        show = messagebox.showwarning if isinstance(value, PartialDelete) else messagebox.showerror
        show(title, message, parent=self)
        self.destroy()

    # --- busy ---

    def _begin(self, title: str, subtitle: str, fn, on_done) -> None:
        """fn(progress) runs on a worker thread; progress() reports and honours Cancel."""
        f = self._swap()
        self._primary = None
        self._busy = True
        self._progress = ProgressState()
        self._status = tk.StringVar(value="Starting…")
        ttk.Label(f, text=title, font=HEADING).pack(anchor="w")
        ttk.Label(f, text=subtitle).pack(anchor="w", pady=(4, 12))
        self._bar = ttk.Progressbar(f, mode="determinate", maximum=1000, length=340)
        self._bar.pack(fill="x")
        ttk.Label(f, textvariable=self._status).pack(anchor="w", pady=(6, 10))
        self._cancel_btn = ttk.Button(f, text="Cancel", command=self._request_cancel)
        self._cancel_btn.pack(anchor="e")
        self._center()

        progress = self._progress.callback
        self._task = BackgroundTask(lambda: fn(progress))
        self._task.start()
        self.after(100, lambda: self._poll(on_done))

    def _request_cancel(self) -> None:
        self._progress.request_cancel()
        self._cancel_btn.configure(state="disabled", text="Cancelling…")

    def _poll(self, on_done) -> None:
        result = self._task.poll()
        if result is None:
            text, fraction = self._progress.snapshot()
            self._bar["value"] = int(fraction * 1000)
            self._status.set(text)
            self.after(100, lambda: self._poll(on_done))
            return
        self._busy = False
        on_done(*result)


# ---------- entry point ----------

def _enable_dpi_awareness() -> None:
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # crisp text on high-DPI screens
    except (ImportError, AttributeError, OSError):
        pass


def _fatal(message: str) -> None:
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("Cloak", message, parent=root)
    root.destroy()


def _shell_command(which: str) -> int:
    """`Cloak.exe install-shell` / `uninstall-shell`: works from the packaged exe (no console)."""
    root = tk.Tk()
    root.withdraw()
    try:
        if which == "install-shell":
            winshell.install()
            messagebox.showinfo(
                "Cloak",
                "Installed.\n\nRight-click a folder and choose \u201cLock with Cloak\u201d "
                "(on Windows 11: Show more options).\nDouble-click a .locked file to unlock it.\n\n"
                "If you move or delete the Cloak program folder, run install-shell again.",
                parent=root,
            )
        else:
            winshell.uninstall()
            messagebox.showinfo("Cloak", "The Explorer integration was removed.", parent=root)
        return 0
    except CloakError as e:
        messagebox.showerror("Cloak", str(e), parent=root)
        return 1
    finally:
        root.destroy()


def _run(argv: list[str]) -> int:
    if len(argv) == 1 and argv[0] in ("install-shell", "uninstall-shell"):
        _enable_dpi_awareness()
        return _shell_command(argv[0])

    mode, target = None, None
    if argv:
        if len(argv) != 2 or argv[0] not in ("lock", "unlock"):
            _fatal("Usage: cloak-gui [lock <folder> | unlock <file> | install-shell | uninstall-shell]")
            return 2
        mode, target = argv[0], Path(os.path.abspath(argv[1]))
        if mode == "lock" and not target.is_dir():
            _fatal(f"Not a folder:\n{target}")
            return 1
        if mode == "unlock" and not target.is_file():
            _fatal(f"File not found:\n{target}")
            return 1
        detach_from_folder()    # target is absolute by now, so this is safe

    _enable_dpi_awareness()
    App(mode, target).mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        return _run(argv)
    except Exception:
        path = crashlog.log_exception(*sys.exc_info())
        try:
            _fatal("Cloak could not start." + (f"\n\nDetails were saved to:\n{path}" if path else ""))
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
