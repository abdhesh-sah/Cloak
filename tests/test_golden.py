# tests/test_golden.py: files made by OLD versions of Cloak must keep unlocking forever.
#
# If one of these fails you have broken compatibility with files people already have.
# Do NOT regenerate the fixture to make the test pass (see tests/make_golden.py).
import struct
from pathlib import Path

import pytest

from cloak.errors import WrongPasswordOrCorrupted
from cloak.kdf import KdfParams
from cloak.stream import HEADER_LEN
from cloak.vault import lock_folder, unlock_file
from tests.golden_tree import CHUNK_SIZE, FOLDER_NAME, MTIME, PASSWORD, expected_snapshot
from tests.test_archive import snapshot

GOLDEN = Path(__file__).parent / "data" / "golden-v2.locked"
FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)   # tests only!


@pytest.fixture
def out(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    return d


def test_golden_file_still_unlocks_to_the_exact_original(out):
    before = GOLDEN.read_bytes()
    restored = unlock_file(GOLDEN, PASSWORD, dest_parent=out, keep_locked=True)
    assert restored.name == FOLDER_NAME
    assert snapshot(restored) == expected_snapshot()
    assert int((restored / "hello.txt").stat().st_mtime) == MTIME
    assert GOLDEN.read_bytes() == before          # the fixture itself is never modified


def test_equivalent_unicode_spellings_of_the_password_still_work(out):
    # "é" as one character vs "e" + combining accent must give the same key, forever.
    decomposed = PASSWORD.replace("\u00e9", "e\u0301")
    assert decomposed != PASSWORD
    restored = unlock_file(GOLDEN, decomposed, dest_parent=out, keep_locked=True)
    assert snapshot(restored) == expected_snapshot()


def test_golden_file_rejects_a_wrong_password(out):
    with pytest.raises(WrongPasswordOrCorrupted):
        unlock_file(GOLDEN, "not-the-password", dest_parent=out, keep_locked=True)
    assert list(out.iterdir()) == []              # and leaves nothing behind


def test_golden_file_was_made_with_the_default_settings():
    head = GOLDEN.read_bytes()[:HEADER_LEN]
    magic, version, time_cost, memory_kib, parallelism, _salt, _prefix, chunk = struct.unpack(
        ">4sBIII16s7sI", head
    )
    assert (magic, version) == (b"CLOK", 2)
    assert (time_cost, memory_kib, parallelism) == (3, 65536, 4)
    assert chunk == CHUNK_SIZE
    assert (GOLDEN.stat().st_size - HEADER_LEN) > 2 * (CHUNK_SIZE + 16)   # several chunks


def test_new_files_use_the_layout_documented_in_FORMAT_md(tmp_path):
    folder = tmp_path / "F"
    folder.mkdir()
    (folder / "a.txt").write_text("x")
    locked = lock_folder(folder, "correct horse battery", FAST)
    head = locked.read_bytes()[:HEADER_LEN]
    assert HEADER_LEN == 44
    assert head[0:4] == b"CLOK" and head[4] == 2
    assert struct.unpack(">III", head[5:17]) == (1, 64, 1)       # time, memory KiB, lanes
    assert len(head[17:33]) == 16 and len(head[33:40]) == 7       # salt, nonce prefix
    assert struct.unpack(">I", head[40:44])[0] == 1 << 20         # chunk size
