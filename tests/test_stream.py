import io
import os
import struct

import pytest

from cloak.cipher import TAG_LEN, CloakError, NotACloakFile, WrongPasswordOrCorrupted
from cloak.kdf import KdfParams
from cloak.stream import DEFAULT_CHUNK_SIZE, HEADER_LEN, decrypt_stream, encrypt_stream

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!


def enc(data: bytes, password: str = "pw", chunk_size: int = 16) -> bytes:
    out = io.BytesIO()
    encrypt_stream(io.BytesIO(data), out, password, FAST, chunk_size)
    return out.getvalue()


def dec(blob: bytes, password: str = "pw") -> bytes:
    out = io.BytesIO()
    decrypt_stream(io.BytesIO(blob), out, password)
    return out.getvalue()


@pytest.mark.parametrize("size", [0, 1, 15, 16, 17, 31, 32, 33, 48, 100])
def test_roundtrip_around_chunk_boundaries(size):
    data = os.urandom(size)
    blob = enc(data)
    assert dec(blob) == data
    chunks = max(1, -(-size // 16))  # ceiling division, at least one chunk
    assert len(blob) == HEADER_LEN + size + chunks * TAG_LEN


def test_roundtrip_with_default_chunk_size():
    data = os.urandom(2_500_000)  # 3 chunks of 1 MiB
    assert dec(enc(data, chunk_size=DEFAULT_CHUNK_SIZE)) == data


def test_works_with_real_files(tmp_path):
    plain, sealed, restored = (tmp_path / n for n in ("plain.bin", "sealed.bin", "restored.bin"))
    plain.write_bytes(os.urandom(300_000))
    with open(plain, "rb") as s, open(sealed, "wb") as d:
        encrypt_stream(s, d, "pw", FAST, chunk_size=64 * 1024)
    with open(sealed, "rb") as s, open(restored, "wb") as d:
        decrypt_stream(s, d, "pw")
    assert restored.read_bytes() == plain.read_bytes()


def test_wrong_password_rejected():
    with pytest.raises(WrongPasswordOrCorrupted):
        dec(enc(b"x" * 100), "wrong")


def test_same_input_encrypts_differently_each_time():
    assert enc(b"x" * 100) != enc(b"x" * 100)


def test_truncation_at_chunk_boundary_detected():
    blob = enc(os.urandom(48))              # 3 full chunks, each 16 + 16 tag = 32 bytes
    with pytest.raises(WrongPasswordOrCorrupted):
        dec(blob[:-32])                      # drop the whole last chunk


def test_truncation_mid_chunk_detected():
    with pytest.raises(CloakError):
        dec(enc(os.urandom(48))[:-5])


def test_header_only_file_rejected():
    with pytest.raises(NotACloakFile):
        dec(enc(os.urandom(48))[:HEADER_LEN])


def test_appended_data_detected():
    blob = enc(os.urandom(48))
    with pytest.raises(CloakError):
        dec(blob + b"\x00" * 5)
    with pytest.raises(CloakError):
        dec(blob + os.urandom(32))


def test_reordered_chunks_detected():
    blob = enc(os.urandom(48))
    body = blob[HEADER_LEN:]
    c0, c1, c2 = body[:32], body[32:64], body[64:]
    with pytest.raises(WrongPasswordOrCorrupted):
        dec(blob[:HEADER_LEN] + c1 + c0 + c2)


def test_every_single_byte_flip_is_detected():
    blob = enc(os.urandom(20))               # 2 chunks; flip each byte of the whole file
    for i in range(len(blob)):
        tampered = bytearray(blob)
        tampered[i] ^= 0xFF
        with pytest.raises(CloakError):
            dec(bytes(tampered))


def test_hostile_chunk_size_rejected():
    blob = bytearray(enc(b"data"))
    struct.pack_into(">I", blob, 40, 1 << 30)  # offset 40 = chunk_size field
    with pytest.raises(NotACloakFile):
        dec(bytes(blob))


def test_random_garbage_rejected():
    with pytest.raises(NotACloakFile):
        dec(os.urandom(500))