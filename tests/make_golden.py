"""Regenerate tests/data/golden-v2.locked.

!!  DO NOT RUN THIS TO MAKE A FAILING TEST PASS.  !!
The golden file proves that files created by an OLD version of Cloak can still be
unlocked. If test_golden.py fails, you broke compatibility: fix the code, or bump the
format VERSION and keep reading the old one. Only regenerate this file when you are
deliberately adding a NEW golden file for a NEW format version.

Run from the repository root:   python -m tests.make_golden
"""

import shutil
import sys
import tempfile
from pathlib import Path

from cloak.vault import lock_folder
from tests.golden_tree import CHUNK_SIZE, FOLDER_NAME, PASSWORD, build

TARGET = Path(__file__).parent / "data" / "golden-v2.locked"


def main() -> int:
    if TARGET.exists():
        print(f"{TARGET} already exists. Delete it yourself if you really mean to replace it.")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / FOLDER_NAME
        build(folder)
        # real default Argon2 settings on purpose; small chunks so there are several
        locked = lock_folder(folder, PASSWORD, chunk_size=CHUNK_SIZE)
        TARGET.parent.mkdir(exist_ok=True)
        shutil.copy(locked, TARGET)
    print(f"Wrote {TARGET} ({TARGET.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
