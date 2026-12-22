# Cloak

Lock a folder with a password. Cloak packs the folder into a single encrypted
`<name>.locked` file, **verifies that it can be decrypted and matches the original**,
and only then deletes the original folder.

- **Encryption:** AES-256-GCM, in 1 MiB authenticated chunks (STREAM construction), so
  huge folders never need to fit in memory and any reordering, duplication, truncation
  or tampering is detected.
- **Password hashing:** Argon2id (3 passes, 64 MiB, 4 lanes) with a fresh random salt for
  every file. The settings are stored in the file header and authenticated.
- **Interfaces:** command line (`cloak`), a small Tk GUI (`cloak-gui`) and an optional
  Windows Explorer right-click entry.

Requires Python 3.12+.

**First time?** Lock a throwaway folder with `--keep-original` (a checkbox in the GUI) so
nothing is deleted until you have checked that the locked copy unlocks.

## Install

```
pip install -e .
```

## Use

```
cloak lock "C:\Users\me\Secret Photos"       # -> Secret Photos.locked (original removed after verification)
cloak lock "Secret Photos" --anonymous        # -> locked-1a2b3c4d.locked (file name does not reveal the folder name)
cloak lock "Secret Photos" --keep-original    # safe first test run: nothing is deleted
cloak unlock "Secret Photos.locked"           # restores the folder next to the file
cloak unlock x.locked --dest D:\restore --keep-locked
cloak edit "Secret Photos.locked"              # unlock, work on it, lock again (Enter, Ctrl+C, or when you walk away)
cloak lock "Secret Photos" --replace          # update an existing .locked file (old version kept as .prev)

cloak --version
cloak install-shell                           # Windows: right-click "Lock with Cloak", double-click .locked to unlock
cloak uninstall-shell
cloak-gui                                     # graphical version (progress bar and Cancel button included)
```

Passwords must be at least 12 characters and not obviously weak (common words, keyboard
runs, repeated patterns, or common passwords disguised with digits and symbols).
**Four or more random words** make an excellent password.
**If you forget the password, the data cannot be recovered. By anyone. Ever.**

## Edit in place (auto-relock)

`cloak edit "Secret Photos.locked"` (or tick **Open for editing** when unlocking in the GUI)
unlocks the folder next to the file, **keeps the `.locked` file**, and locks the folder again
when you press Enter / **Lock now**, or after 10 minutes (adjustable) with no keyboard or
mouse input anywhere on the PC (Windows). While it is open, the files are plain on disk:
anyone using the PC can read them, so close the session when you are done.

How it stays safe:

- Locking again re-encrypts, **verifies**, and only then replaces the `.locked` file
  atomically. The version from before the session is kept as `<name>.locked.prev`
  (one generation; a hard link, so it costs no extra space on NTFS). Deleted a file by
  mistake? Rename or unlock the `.prev` file.
- If anything fails before the replacement (disk full, a file changed while locking,
  Cancel), the folder and the old `.locked` file are exactly as they were, and you can try
  again.
- If the `.locked` file was changed by something else while the folder was open, Cloak
  refuses to overwrite it.
- If the new file was saved but the folder could not be fully removed (a program still
  has a file open), the session is **over**: your changes are safe in the `.locked` file,
  and the leftover folder must be deleted by hand. It is never locked again, because it
  may be incomplete.
- After a crash or power cut the plain folder and the old `.locked` file are both still
  there. Update the file with `cloak lock "<folder>" --replace`.

Limits: the idle timer watches input, not file activity, so a long video or a download
running while you are away can be locked out from under you (the lock then fails safely if
a program holds the files open). Windows locking (Win+L), sleep and sign-out are not
detected separately: the idle timer simply keeps counting.

## Safety guarantees

- The original is deleted only after the encrypted file is written, flushed to disk,
  decrypted again from scratch and compared with the original's file list and sizes.
- Cancelling (GUI button, Ctrl+C) at any time before that point leaves the original
  untouched and removes the temporary file.
- Unlocking extracts into a temporary directory, authenticates the *entire* file, and
  only then moves the folder into place. A wrong password or damaged file leaves the
  `.locked` file untouched and no partial output behind.
- Nothing is ever overwritten, with one exception you must ask for (`--replace`, or an
  editing session): an existing `.locked` file is replaced atomically only after the new
  one is verified, and the old one is kept as `.prev`.
- Links/junctions, drive roots, system folders, your profile folder and the folder the
  program is running from are refused. Free disk space is checked before locking and
  before unlocking.
- Archives are extracted with Python's strict `data` tar filter (no `..`, absolute paths
  or dangerous links) and must contain exactly one top-level folder.
- Names that Windows cannot create (`CON`, `a:b`, trailing dots...) are refused at lock
  time, so a folder you lock on Linux can still be unlocked on Windows. Use
  `--allow-nonportable-names` if you will only ever unlock on the same system.

## Threat model: what Cloak does and does not protect against

**Protects against**

- Someone who gets the `.locked` file (stolen laptop or drive, cloud backup leak, shared
  USB stick) and tries to read or modify it without the password.
- Offline password guessing, made expensive by Argon2id (but see "weak passwords").
- Silent corruption or tampering: any change to the file is detected on unlock.

**Does not protect against**

- **Weak or reused passwords.** The password is the only secret. Cloak rejects obviously
  weak ones, but cannot make a guessable password strong.
- **Malware or someone watching you** while the folder is unlocked, or while you type
  the password (keyloggers, screen capture).
- **Leftover plaintext.** Deleting the original folder is an ordinary delete, *not a
  secure wipe*. On SSDs, journaling file systems, snapshots, cloud-synced folders
  (OneDrive, Dropbox), the Recycle Bin or backups, old copies of the original data may
  still exist. If that matters, lock folders that were never synced or backed up, and use
  full-disk encryption (BitLocker, FileVault, LUKS) as well.
- **Metadata.** The file size roughly reveals how much data is inside, and the
  `.locked` file name reveals the folder name unless you use `--anonymous` / "Hide the
  folder name". Names and sizes of the files *inside* are encrypted.
- **Forgotten passwords.** There is no recovery mechanism or backdoor.

Cloak has not had an independent security audit. The construction follows well-known
patterns, but please get an external review before relying on it for highly sensitive data.

## File format (v2)

The full byte-level specification is in [FORMAT.md](FORMAT.md).

```
header (44 bytes): "CLOK" | version=2 | time_cost | memory_kib | parallelism | salt(16) | nonce_prefix(7) | chunk_size
then chunks:       AES-256-GCM(chunk) + 16-byte tag, nonce = nonce_prefix | chunk_index(4) | final_flag(1)
```

The header is authenticated as associated data in every chunk; the final chunk carries
the `final` flag, so truncation and extension are detected. (`cipher.py` contains an older
single-blob format, v1, kept only for small in-memory payloads.)

## Development

```
pip install -e ".[dev]"
python -m pyflakes src tests
python -m pytest
```

`tests/test_golden.py` unlocks a committed file made by an earlier version. If it ever fails,
you have broken compatibility with files people already have: fix the code (or bump the
format version), never regenerate the fixture to make the test pass.

Tests for Windows-only code (`winshell`) are skipped on other systems; CI runs the
suite on Windows, Linux and macOS. `examples/` has small demo and benchmark scripts
(run them from the repository root).

## Windows installer

```
.\packaging\build.ps1                       # builds dist\Cloak (needed first)
winget install JRSoftware.InnoSetup          # once
.\installer\build-installer.ps1             # -> ..\Cloak-releases\Cloak-Setup-<version>.exe
```

`Cloak-Setup-<version>.exe` installs for the current user only (no administrator rights),
adds a Start menu entry, registers the right-click menu and `.locked` association through
`Cloak.exe install-shell --quiet`, and the normal Windows **Uninstall** removes both again.
It never touches your `.locked` files or folders. Like the program, the installer is unsigned.
If you copied Cloak to `%LOCALAPPDATA%\Programs\Cloak` by hand before, delete that folder
first (after `Cloak.exe uninstall-shell`) so no old files are left behind.

## Windows program (no Python needed)

```
pip install -e ".[build]"
.\packaging\build.ps1                       # -> dist\Cloak\Cloak.exe (a folder: copy all of it)
```

Copy the whole `dist\Cloak` folder somewhere permanent (for example
`%LOCALAPPDATA%\Programs\Cloak`), then run `Cloak.exe install-shell` from there to add the
right-click entry and the `.locked` association. `Cloak.exe uninstall-shell` removes them.
Run `uninstall-shell` before deleting or moving the folder.

The exe is **not code-signed**, so Windows SmartScreen may warn on first run, and some
antivirus products flag unsigned PyInstaller programs. When publishing a release, include the
SHA-256 of the zip so people can verify what they downloaded.
Unexpected crashes are written to `%LOCALAPPDATA%\Cloak\crash.log` (command word and
traceback only: no file names, folder names or passwords).

## License

MIT. See [LICENSE](LICENSE).
