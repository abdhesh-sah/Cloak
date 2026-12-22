"""Tkinter GUI: password dialogs and a progress window with a Cancel button.

Usage:  cloak-gui                      (home screen)
        cloak-gui lock <folder>        (what the right-click menu calls)
        cloak-gui unlock <file>

All logic that does not need widgets lives in uilogic.py (unit-tested without Tk).
"""

import ctypes
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk

from . import __version__, crashlog, winshell
from .errors import Cancelled, CloakError, WrongPasswordOrCorrupted
from .idle import IdleTimer
from .session import EditSession
from .uilogic import (
    BackgroundTask,
    ProgressState,
    describe_error,
    detach_from_folder,
    format_countdown,
    lock_form_state,
    parse_idle_minutes,
)
from .vault import PartialDelete, lock_folder, unlock_file

__all__ = ["App", "BackgroundTask", "describe_error", "main"]

APP_TITLE = f"Cloak {__version__}"
APP_VERSION = f"version {__version__}"
FOOTER_TEXT = "Secure Encryption • AES-256"

BG_DARK = "#0b101a"
CARD_BG = "#111624"
BTN_BG = "#182032"
BTN_HOVER = "#202a40"
BORDER_DIM = "#2b354b"
TEXT_PRIMARY = "#f3f6fc"
TEXT_MUTED = "#94a3b8"
CYAN = "#25d4e8"
VIOLET = "#7c4dff"
HEADING = ("Segoe UI", 14, "bold")
ERROR_COLOR = "#f87171"


def resource_path(rel_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    candidate = base / rel_path
    if candidate.exists():
        return candidate
    return Path(sys.executable).resolve().parent / rel_path


def _icon_path() -> Path | None:
    candidate = resource_path("assets/cloak.ico")
    return candidate if candidate.exists() else None


def enable_windows_dark_titlebar(hwnd: int) -> None:
    if sys.platform != "win32":
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        for attr in (20, 19):
            result = dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
            if result == 0:
                break
    except Exception:
        pass


def make_gradient_border_photo(
    width: int, height: int, radius: int = 10, border_px: int = 2
) -> ImageTk.PhotoImage:
    gradient = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(gradient)
    for x in range(width):
        ratio = x / max(width - 1, 1)
        color = tuple(
            round(start + (end - start) * ratio)
            for start, end in zip((0x25, 0xD4, 0xE8), (0x7C, 0x4D, 0xFF))
        )
        draw.line((x, 0, x, height), fill=(*color, 255))

    mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=255)
    mask_draw.rounded_rectangle(
        (border_px, border_px, width - 1 - border_px, height - 1 - border_px),
        max(radius - border_px, 2),
        fill=0,
    )
    gradient.putalpha(mask)
    return ImageTk.PhotoImage(gradient)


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
        self.configure(bg=BG_DARK)
        self.geometry("560x420")
        self.minsize(500, 380)
        self.resizable(True, True)
        self._configure_styles()
        self._logo_photo: ImageTk.PhotoImage | None = None
        ico = _icon_path()
        if ico is not None:
            try:
                self.iconbitmap(default=str(ico))
            except tk.TclError:
                pass
            try:
                with Image.open(ico) as image:
                    pil_logo = image.convert("RGBA").resize(
                        (96, 96), Image.Resampling.LANCZOS
                    )
                self._logo_photo = ImageTk.PhotoImage(pil_logo)
            except (OSError, ValueError):
                self._logo_photo = None
        self.title(APP_TITLE)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Return>", self._on_return)
        self._mode = mode
        self._target = target
        self._frame: ttk.Frame | None = None
        self._primary: ttk.Button | None = None   # button that Enter should press
        self._busy = False
        self._kept_original = False
        self._task: BackgroundTask | None = None
        self._session: EditSession | None = None    # an unlocked folder we must lock again
        self._timer: IdleTimer | None = None
        self._tick_job = None
        self._idle_minutes = 10

        if mode == "lock":
            self._show_lock_form()
        elif mode == "unlock":
            self._show_unlock_form()
        else:
            self._show_home()

        self.update_idletasks()
        enable_windows_dark_titlebar(self.winfo_id())

        # come to the front when launched from the right-click menu
        self.lift()
        self.attributes("-topmost", True)
        self.after(300, lambda: self.attributes("-topmost", False))

    # --- plumbing ---

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(
            ".",
            background=CARD_BG,
            foreground=TEXT_PRIMARY,
            font=("Segoe UI", 10),
        )
        style.configure("TFrame", background=CARD_BG)
        style.configure("Card.TFrame", background=CARD_BG)
        style.configure("TLabel", background=CARD_BG, foreground=TEXT_PRIMARY)
        style.configure("Muted.TLabel", foreground=TEXT_MUTED)
        style.configure(
            "TButton", background=BTN_BG, foreground=TEXT_PRIMARY, padding=(12, 8),
            borderwidth=0, focuscolor=CARD_BG,
        )
        style.map(
            "TButton",
            background=[("active", BTN_HOVER), ("disabled", CARD_BG)],
            foreground=[("disabled", TEXT_MUTED)],
        )
        style.configure(
            "TEntry", fieldbackground=BG_DARK, foreground=TEXT_PRIMARY,
            insertcolor=TEXT_PRIMARY,
        )
        style.configure(
            "TSpinbox", fieldbackground=BG_DARK, foreground=TEXT_PRIMARY,
            insertcolor=TEXT_PRIMARY, arrowcolor=TEXT_PRIMARY,
        )
        style.configure(
            "TCheckbutton", background=CARD_BG, foreground=TEXT_PRIMARY,
            padding=(0, 4),
        )
        style.map("TCheckbutton", background=[("active", CARD_BG)])
        style.configure(
            "Horizontal.TProgressbar", troughcolor=BG_DARK, background=CYAN,
        )

    def _swap(self) -> ttk.Frame:
        if self._frame is not None:
            self._frame.destroy()
        self._frame = ttk.Frame(self, style="Card.TFrame", padding=30)
        self._frame.pack(fill="both", expand=True, padx=24, pady=24)
        ttk.Label(
            self._frame, text=FOOTER_TEXT, style="Muted.TLabel"
        ).pack(side="bottom", pady=(12, 0))
        return self._frame

    def _center(self) -> None:
        self.update_idletasks()
        w = max(self.winfo_width(), self.winfo_reqwidth())
        h = max(self.winfo_height(), self.winfo_reqheight())
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 3
        self.geometry(f"{w}x{h}+{x}+{y}")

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
        if self._session is not None:
            self._close_session_window()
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
        header = ttk.Frame(f)
        header.pack(fill="x", pady=(0, 18))
        if self._logo_photo is not None:
            tk.Label(header, image=self._logo_photo, bg=CARD_BG).pack(
                side="left", padx=(0, 20)
            )
        title_col = ttk.Frame(header)
        title_col.pack(side="left", anchor="w")
        ttk.Label(
            title_col, text="Cloak", font=("Segoe UI", 34, "bold")
        ).pack(anchor="w")
        ttk.Label(
            title_col, text=APP_VERSION, style="Muted.TLabel",
            font=("Segoe UI", 14),
        ).pack(anchor="w")
        ttk.Label(
            f, text="Lock a folder with a password, or unlock one.",
            font=("Segoe UI", 12),
        ).pack(anchor="w", pady=(0, 22))

        self._lock_border_img = make_gradient_border_photo(440, 54)
        lock_canvas = tk.Canvas(
            f, width=440, height=54, bg=CARD_BG, highlightthickness=0, cursor="hand2"
        )
        lock_canvas.pack(fill="x", pady=(0, 12))
        lock_canvas.create_image(0, 0, anchor="nw", image=self._lock_border_img)
        lock_rect = lock_canvas.create_rectangle(
            3, 3, 437, 51, fill=BTN_BG, outline=""
        )
        lock_canvas.create_text(
            220, 27, text="Lock a folder…", font=("Segoe UI", 13), fill=TEXT_PRIMARY
        )
        lock_canvas.bind("<Enter>", lambda _event: lock_canvas.itemconfig(lock_rect, fill=BTN_HOVER))
        lock_canvas.bind("<Leave>", lambda _event: lock_canvas.itemconfig(lock_rect, fill=BTN_BG))
        lock_canvas.bind("<Button-1>", lambda _event: self._pick_folder())
        ttk.Button(
            f, text="Unlock a .locked file…", command=self._pick_file, padding=(10, 12)
        ).pack(fill="x", pady=(0, 10))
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
        self._replace = tk.BooleanVar()
        existing = self._target.with_name(self._target.name + ".locked")
        if existing.exists():
            ttk.Checkbutton(
                f, text=f"Replace the existing “{existing.name}” (the old one is kept as .prev)",
                variable=self._replace).pack(anchor="w")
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
        replace = self._replace.get()
        self._kept_original = keep_original
        self._begin(
            f"Locking “{target.name}”…",
            "Encrypting and verifying. Please keep this window open.",
            lambda progress: lock_folder(
                target, password, progress=progress, anonymous=anonymous,
                keep_original=keep_original, replace=replace,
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
        self._edit_mode, self._edit_minutes = tk.BooleanVar(), tk.StringVar(value="10")

        ttk.Label(f, text=f"Unlock “{self._target.name}”", font=HEADING).pack(anchor="w", pady=(0, 10))
        ttk.Label(f, text="Password").pack(anchor="w")
        e1 = ttk.Entry(f, textvariable=self._pw, show="•", width=42)
        e1.pack(fill="x")
        self._entries = [e1]
        ttk.Checkbutton(f, text="Show password", variable=self._show,
                        command=self._toggle_show).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(f, text="Keep the .locked file after unlocking",
                        variable=self._keep).pack(anchor="w")
        ttk.Checkbutton(f, text="Open for editing: lock it again automatically",
                        variable=self._edit_mode, command=self._sync_edit_controls).pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(f)
        row.pack(anchor="w", padx=(22, 0))
        ttk.Label(row, text="after").pack(side="left")
        self._minutes_box = ttk.Spinbox(row, from_=1, to=240, width=4, state="disabled",
                                        textvariable=self._edit_minutes)
        self._minutes_box.pack(side="left", padx=4)
        ttk.Label(row, text="minutes without keyboard or mouse activity").pack(side="left")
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

    def _sync_edit_controls(self) -> None:
        self._minutes_box.configure(state="normal" if self._edit_mode.get() else "disabled")

    def _start_unlock(self) -> None:
        target, password, keep = self._target, self._pw.get(), self._keep.get()
        if self._edit_mode.get():
            self._idle_minutes = parse_idle_minutes(self._edit_minutes.get())
            self._begin(
                f"Opening “{target.name}”…",
                "Decrypting and verifying. Please keep this window open.",
                lambda progress: EditSession.open(target, password, progress=progress),
                self._after_open_for_editing,
            )
            return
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

    # --- editing session: unlocked, locks itself again ---

    def _after_open_for_editing(self, status: str, value) -> None:
        if status == "ok":
            self._session = value
            self._timer = IdleTimer(self._idle_minutes * 60)
            _open_in_explorer(value.working)
            self._show_session()
            return
        if isinstance(value, Cancelled):
            self.destroy()
            return
        _log_if_unexpected(value)
        title, message = describe_error(value)
        if isinstance(value, WrongPasswordOrCorrupted):
            self._show_unlock_form(notice=message)
            return
        messagebox.showerror(title, message, parent=self)
        self.destroy()

    def _show_session(self, notice: str = "") -> None:
        f = self._swap()
        self.title(f"Cloak {__version__} - Unlocked for editing")
        session = self._session
        self._countdown = tk.StringVar()
        ttk.Label(f, text=f"“{session.working.name}” is unlocked", font=HEADING).pack(anchor="w")
        ttk.Label(f, text=str(session.working), wraplength=380,
                  foreground="#666666").pack(anchor="w", pady=(2, 10))
        ttk.Label(f, text="Work on your files. Cloak locks the folder again when you press "
                          "Lock now, or when you stop using the keyboard and mouse.",
                  wraplength=380).pack(anchor="w")
        ttk.Label(f, textvariable=self._countdown, font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(10, 0))
        ttk.Label(f, text="until it locks if you stay away", foreground="#666666").pack(anchor="w")
        ttk.Label(f, text=notice, wraplength=380, foreground=ERROR_COLOR).pack(anchor="w", pady=(8, 0))

        buttons = ttk.Frame(f)
        buttons.pack(fill="x", pady=(12, 0))
        lock_btn = ttk.Button(buttons, text="Lock now", command=self._lock_again)
        lock_btn.pack(side="right")
        ttk.Button(buttons, text="Keep open 15 more minutes",
                   command=lambda: self._timer.hold(15 * 60)).pack(side="right", padx=(0, 8))
        ttk.Button(buttons, text="Open folder",
                   command=lambda: _open_in_explorer(session.working)).pack(side="left")
        self._primary = lock_btn
        self._center()
        if self._tick_job is not None:
            self.after_cancel(self._tick_job)
        self._tick()

    def _tick(self) -> None:
        if self._session is None or self._busy:
            return
        self._countdown.set(format_countdown(self._timer.remaining()))
        if self._timer.expired():
            self._lock_again()
            return
        self._tick_job = self.after(1000, self._tick)

    def _lock_again(self) -> None:
        session = self._session
        self._begin(
            f"Locking “{session.working.name}” again…",
            "Encrypting and verifying. Please keep this window open.",
            lambda progress: session.relock(progress=progress),
            self._after_relock,
        )

    def _after_relock(self, status: str, value) -> None:
        session = self._session
        if status == "ok":
            self._session = None
            messagebox.showinfo(
                "Locked again",
                f"“{session.working.name}” is locked again.\n\n{value}\n"
                "The version from before this session is kept as .prev next to it.",
                parent=self,
            )
            self.destroy()
            return
        if session.ended:
            # The new .locked file was saved, but the folder could not be fully removed.
            # Never lock this folder again: it may be incomplete.
            self._session = None
            _log_if_unexpected(value)
            title, message = describe_error(value)
            messagebox.showwarning(
                title,
                f"{message}\n\nYour changes ARE saved in the .locked file. "
                "Delete the leftover folder yourself once nothing is using it.",
                parent=self,
            )
            self.destroy()
            return
        # Nothing was replaced: the folder and the old .locked file are exactly as before.
        self._timer.hold(10 * 60)          # do not hammer retries while the problem persists
        if isinstance(value, Cancelled):
            self._show_session("Cancelled. Your folder is still unlocked.")
            return
        _log_if_unexpected(value)
        title, message = describe_error(value)
        messagebox.showerror(title, f"{message}\n\nYour folder is still unlocked and nothing was lost.",
                             parent=self)
        self._show_session("Could not lock again. Fix the problem, then press Lock now.")

    def _close_session_window(self) -> None:
        answer = messagebox.askyesnocancel(
            "Lock before closing?",
            f"“{self._session.working.name}” is still unlocked.\n\n"
            "Yes: lock it again now.\n"
            "No: close Cloak and leave it unlocked (anyone using this PC can read it).\n"
            "Cancel: keep working.",
            parent=self,
        )
        if answer is True:
            self._lock_again()
        elif answer is False:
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


def _shell_command(which: str, quiet: bool = False) -> int:
    """`Cloak.exe install-shell` / `uninstall-shell`: works from the packaged exe (no console).

    --quiet shows no dialogs (the installer uses it); failures then go to the crash log.
    """
    root = None
    if not quiet:
        root = tk.Tk()
        root.withdraw()

    def tell(kind: str, text: str) -> None:
        if root is not None:
            getattr(messagebox, kind)("Cloak", text, parent=root)

    try:
        if which == "install-shell":
            winshell.install()
            tell(
                "showinfo",
                "Installed.\n\nRight-click a folder and choose \u201cLock with Cloak\u201d "
                "(on Windows 11: Show more options).\nDouble-click a .locked file to unlock it.\n\n"
                "If you move or delete the Cloak program folder, run install-shell again.",
            )
        else:
            winshell.uninstall()
            tell("showinfo", "The Explorer integration was removed.")
        return 0
    except CloakError as e:
        if quiet:
            crashlog.log_exception(type(e), e, e.__traceback__)
        tell("showerror", str(e))
        return 1
    finally:
        if root is not None:
            root.destroy()


def _run(argv: list[str]) -> int:
    if argv and argv[0] in ("install-shell", "uninstall-shell") and set(argv[1:]) <= {"--quiet"}:
        quiet = "--quiet" in argv
        if not quiet:
            _enable_dpi_awareness()
        return _shell_command(argv[0], quiet)

    mode, target = None, None
    if argv:
        if len(argv) != 2 or argv[0] not in ("lock", "unlock"):
            _fatal("Usage: cloak-gui [lock <folder> | unlock <file> | install-shell [--quiet] | uninstall-shell [--quiet]]")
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
