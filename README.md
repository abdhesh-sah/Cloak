# Cloak

Cloak is a Windows-focused Python tool that encrypts a folder into a single
`.locked` file and removes the original folder only after the encrypted copy
has been verified.

It uses:

- AES-256-GCM for authenticated encryption
- Argon2id for password-based key derivation
- A streaming TAR archive, so folders do not need to be loaded into memory
- A Tkinter GUI and command-line interface

## Requirements

- Windows
- Python 3.12 or newer

## Installation

From the repository root:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

This installs the `cloak` and `cloak-gui` commands.

## Command-line usage

Lock a folder:

```powershell
cloak lock "C:\Users\me\Documents\Notes"
```

Cloak creates `Notes.locked` next to the folder, asks you to confirm, and asks
for a new password twice. Passwords must contain at least 10 characters and
must pass the built-in strength checks.

To skip the confirmation prompt:

```powershell
cloak lock "C:\Users\me\Documents\Notes" --yes
```

Unlock a file:

```powershell
cloak unlock "C:\Users\me\Documents\Notes.locked"
```

By default, the restored folder is placed beside the `.locked` file and the
`.locked` file is deleted after a successful unlock. Use these options when
needed:

```powershell
cloak unlock "C:\path\Notes.locked" --dest "D:\Restored"
cloak unlock "C:\path\Notes.locked" --keep-locked
```

Show command help:

```powershell
cloak --help
cloak lock --help
cloak unlock --help
```

## GUI

Open the GUI:

```powershell
cloak-gui
```

The GUI also accepts lock and unlock operations directly:

```powershell
cloak-gui lock "C:\Users\me\Documents\Notes"
cloak-gui unlock "C:\Users\me\Documents\Notes.locked"
```

## Windows Explorer integration

Install the per-user Explorer integration:

```powershell
cloak install-shell
```

This adds a **Lock with Cloak** right-click action for folders and associates
`.locked` files with the Cloak GUI. No administrator privileges are required.
Remove the integration with:

```powershell
cloak uninstall-shell
```

## Safety and limitations

- If you forget the password, the contents cannot be recovered.
- The wrong-password and damaged-file errors are intentionally indistinguishable.
- The original folder is deleted only after the `.locked` file is written,
  flushed, read back, and verified.
- Symlinks and junctions are not supported. Cloak refuses to lock a whole drive,
  system folders, the Windows user profile, or a folder containing the current
  working directory or running executable.
- An existing `<folder>.locked` file or restored target folder is never
  overwritten.
- Cloak encrypts file contents and folder structure, but a password alone cannot
  protect against malware, physical access to an unlocked system, or loss of the
  `.locked` file.

## Development

Run the test suite:

```powershell
python -m pip install -r requirements.txt
python -m pytest
```
