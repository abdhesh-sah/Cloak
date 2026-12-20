import os
import struct

import pytest

from cloak.cipher import (
    HEADER_LEN,
    CloakError,
    NotACloakFile,
    WrongPasswordOrCorrupted,
    decrypt,
    encrypt,
)
from cloak.kdf import KdfParams

FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)  # tests only!


def test_roundtrip():
    data = b"secret photos and documents"
    assert decrypt(encrypt(data, "pw", FAST), "pw") == data


def test_roundtrip_empty_data():
    assert decrypt(encrypt(b"", "pw", FAST), "pw") == b""


def test_roundtrip_with_default_params():
    assert decrypt(encrypt(b"hello", "pw"), "pw") == b"hello"


def test_unicode_password_roundtrip():
    assert decrypt(encrypt(b"x", "नमस्ते123", FAST), "नमस्ते123") == b"x"


def test_wrong_password_rejected():
    blob = encrypt(b"data", "right", FAST)
    with pytest.raises(WrongPasswordOrCorrupted):
        decrypt(blob, "wrong")


def test_encrypting_twice_gives_different_output():
    assert encrypt(b"data", "pw", FAST) != encrypt(b"data", "pw", FAST)


def test_ciphertext_does_not_contain_plaintext():
    marker = b"VERY-RECOGNIZABLE-PLAINTEXT"
    assert marker not in encrypt(marker * 10, "pw", FAST)


def test_tampered_ciphertext_rejected():
    blob = bytearray(encrypt(b"important data", "pw", FAST))
    blob[HEADER_LEN] ^= 0x01
    with pytest.raises(WrongPasswordOrCorrupted):
        decrypt(bytes(blob), "pw")


def test_tampered_tag_rejected():
    blob = bytearray(encrypt(b"important data", "pw", FAST))
    blob[-1] ^= 0x01
    with pytest.raises(WrongPasswordOrCorrupted):
        decrypt(bytes(blob), "pw")


@pytest.mark.parametrize("index", range(HEADER_LEN))
def test_any_tampered_header_byte_rejected(index):
    blob = bytearray(encrypt(b"important data", "pw", FAST))
    blob[index] ^= 0xFF
    with pytest.raises(CloakError):
        decrypt(bytes(blob), "pw")


def test_truncated_blob_rejected():
    blob = encrypt(b"important data", "pw", FAST)
    with pytest.raises(CloakError):
        decrypt(blob[:-5], "pw")
    with pytest.raises(NotACloakFile):
        decrypt(blob[:10], "pw")


def test_random_garbage_rejected():
    with pytest.raises(NotACloakFile):
        decrypt(os.urandom(200), "pw")


def test_hostile_memory_setting_rejected_without_hanging():
    blob = bytearray(encrypt(b"data", "pw", FAST))
    struct.pack_into(">I", blob, 9, 1 << 30)  # offset 9 = memory_kib field: claim 1 TiB
    with pytest.raises(NotACloakFile):
        decrypt(bytes(blob), "pw")