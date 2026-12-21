"""The exact contents of tests/data/golden-v2.locked (made by tests/make_golden.py)."""

import os
from pathlib import Path

PASSWORD = "golden-test-password-v2-caf\u00e9-नमस्ते"   # public on purpose: protects nothing
CHUNK_SIZE = 4096        # small, so the file has several chunks (the counter in the nonce is tested)
FOLDER_NAME = "Golden"
MTIME = 1_600_000_000

EXPECTED_FILES = {
    "hello.txt": b"hello, cloak\n",
    "नेपाली.txt": "नमस्ते\n".encode("utf-8"),
    "sub/data.bin": bytes(i % 256 for i in range(3000)),
}
EXPECTED_DIRS = ("empty_dir", "sub")


def expected_snapshot() -> dict[str, bytes | None]:
    """relative path -> file bytes (None for directories), as tests.test_archive.snapshot()."""
    snap: dict[str, bytes | None] = {d: None for d in EXPECTED_DIRS}
    snap.update(EXPECTED_FILES)
    return snap


def build(root: Path) -> None:
    """Create the golden folder at `root` (which must not exist yet)."""
    root.mkdir()
    for d in EXPECTED_DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    for rel, data in EXPECTED_FILES.items():
        (root / rel).write_bytes(data)
        os.utime(root / rel, (MTIME, MTIME))
