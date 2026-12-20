"""Tkinter GUI: password dialogs and a progress window.

Usage:  cloak-gui                      (home screen)
        cloak-gui lock <folder>        (what the right-click menu will call)
        cloak-gui unlock <file>
"""

import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .cipher import CloakError, NotACloakFile, WrongPasswordOrCorrupted
from .policy import check_password_strength
from .vault import (
    InsufficientSpace,
    PartialDelete,
    TargetExists,
    UnsafeFolder,
    VerificationFailed,
    lock_folder,
    unlock_file,
)

HEADING = ("Segoe UI", 12, "bold")
ERROR_COLOR = "#b00020"


# ---------- logic without any widgets (unit-tested) ----------

def describe_error(exc: BaseException) -> tuple[str, str]:
    """Turn an exception into a (title, message) a non-programmer can act on."""
    if isinstance(exc, WrongPasswordOrCorrupted):
        return "Wrong password", "Wrong password, or the file is damaged. Check Caps Lock and try again."
    if isinstance(exc, NotACloakFile):
        return "Not a Cloak file", "This file is not a valid Cloak file, or it is damaged."
    if isinstance(exc, TargetExists):
        return "Already exists", f"{exc}. Move or rename it, then try again. Nothing was changed."
    if isinstance(exc, UnsafeFolder):
        return "This folder cannot be locked", f"{exc}."
    if isinstance(exc, InsufficientSpace):
        return "Not enough disk space", f"{exc}. Nothing was changed."
    if isinstance(exc, VerificationFailed):
        return "Locking failed", f"{exc}\n\nYour original folder was NOT deleted."
    if isinstance(exc, PartialDelete):
        return "Done, but cleanup is needed", str(exc)
    if isinstance(exc, PermissionError):
        return "Access denied", (
            "A file or folder is protected or in use. Close any program using it "
            "(including File Explorer windows) and try again."
        )
    if isinstance(exc, CloakError):
        return "Cloak could not finish", str(exc)
    return "Unexpected error", f"{type(exc).__name__}: {exc}"


class BackgroundTask:
    """Run fn() on a worker thread. The UI thread polls for the result."""

    def __init__(self, fn):
        self._fn = fn
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run)  # not a daemon: it must finish

    def _run(self) -> None:
        try:
            self._queue.put(("ok", self._fn()))
        except Exception as exc:  # noqa: BLE001 - everything is reported to the UI
            self._queue.put(("error", exc))

    def start(self) -> None:
        self._thread.start()

    def poll(self):
        """Return None while running, then ("ok", value) or ("error", exception)."""
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None


# ---------- the windows ----------

def _open_in_explorer(path: Path) -> None:
    try:
        os.startfile(path)  # Windows only
    except (AttributeError, OSError):
        pass


class App(tk.Tk):
    def __init__(self, mode: str | None, target: Path | None):
        super().__init__()
        self.title("Cloak")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Return>", self._on_return)
        self._mode = mode
        self._target = target
        self._frame: ttk.Frame | None = None
        self._primary: ttk.Button | None = None   # button that Enter should press
        self._busy = False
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
                "Cloak is still working. Closing now could leave temporary files behind.",
                parent=self,
            )
            return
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
        self.title("Cloak - Lock folder")
        self._pw, self._pw2 = tk.StringVar(), tk.StringVar()
        self._show, self._understood, self._msg = tk.BooleanVar(), tk.BooleanVar(), tk.StringVar()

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
        pw, repeat = self._pw.get(), self._pw2.get()
        problem = check_password_strength(pw) if pw else None
        if not pw:
            message = "Tip: four or more random words make a strong password."
        elif problem:
            message = problem
        elif repeat and repeat != pw:
            message = "Passwords do not match."
        else:
            message = ""
        self._msg.set(message)
        ok = bool(pw) and problem is None and pw == repeat and self._understood.get()
        self._go.configure(state="normal" if ok else "disabled")

    def _start_lock(self) -> None:
        target, password = self._target, self._pw.get()
        self._begin(
            f"Locking “{target.name}”…",
            "Encrypting and verifying. Please keep this window open.",
            lambda: lock_folder(target, password),
            self._after_lock,
        )

    def _after_lock(self, status: str, value) -> None:
        if status == "ok":
            messagebox.showinfo("Locked", f"Your folder is locked:\n{value}", parent=self)
            self.destroy()
            return
        title, message = describe_error(value)
        show = messagebox.showwarning if isinstance(value, PartialDelete) else messagebox.showerror
        show(title, message, parent=self)
        self.destroy()

    # --- unlock ---

    def _show_unlock_form(self, notice: str = "") -> None:
        f = self._swap()
        self.title("Cloak - Unlock folder")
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
            lambda: unlock_file(target, password, keep_locked=keep),
            self._after_unlock,
        )

    def _after_unlock(self, status: str, value) -> None:
        if status == "ok":
            _open_in_explorer(value)
            self.destroy()
            return
        title, message = describe_error(value)
        if isinstance(value, WrongPasswordOrCorrupted):
            self._show_unlock_form(notice=message)       # stay open; try again
            return
        show = messagebox.showwarning if isinstance(value, PartialDelete) else messagebox.showerror
        show(title, message, parent=self)
        self.destroy()

    # --- busy ---

    def _begin(self, title: str, subtitle: str, fn, on_done) -> None:
        f = self._swap()
        self._primary = None
        self._busy = True
        ttk.Label(f, text=title, font=HEADING).pack(anchor="w")
        ttk.Label(f, text=subtitle).pack(anchor="w", pady=(4, 12))
        bar = ttk.Progressbar(f, mode="indeterminate", length=340)
        bar.pack(fill="x")
        bar.start(12)
        self._center()

        self._task = BackgroundTask(fn)
        self._task.start()
        self.after(100, lambda: self._poll(on_done))

    def _poll(self, on_done) -> None:
        result = self._task.poll()
        if result is None:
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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    mode, target = None, None
    if argv:
        if len(argv) != 2 or argv[0] not in ("lock", "unlock"):
            _fatal("Usage: cloak-gui [lock <folder> | unlock <file>]")
            return 2
        mode, target = argv[0], Path(argv[1])
        if mode == "lock" and not target.is_dir():
            _fatal(f"Not a folder:\n{target}")
            return 1
        if mode == "unlock" and not target.is_file():
            _fatal(f"File not found:\n{target}")
            return 1

    _enable_dpi_awareness()
    App(mode, target).mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())