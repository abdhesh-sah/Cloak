"""LEGACY single-blob format (v1): encrypt/decrypt a whole byte string in memory.

Folder locking uses the streaming format in stream.py (v2). This module is kept
for small payloads and for backwards-compatible imports of the names below.
"""

import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import CloakError, NotACloakFile, WrongPasswordOrCorrupted
from .kdf import (
    DEFAULT_PARAMS,
    MAX_MEMORY_KIB,
    MAX_PARALLELISM,
    MAX_TIME_COST,
    SALT_LEN,
    KdfParams,
    derive_key,
    new_salt,
)

MAGIC = b"CLOK"
VERSION = 1
NONCE_LEN = 12
TAG_LEN = 16

# magic, version, time_cost, memory_kib, parallelism, salt, nonce  (big-endian, no padding)
_HEADER = struct.Struct(f">4sBIII{SALT_LEN}s{NONCE_LEN}s")
HEADER_LEN = _HEADER.size  # 45


def encrypt(plaintext: bytes, password: str, params: KdfParams = DEFAULT_PARAMS) -> bytes:
    salt = new_salt()
    nonce = os.urandom(NONCE_LEN)
    header = _HEADER.pack(
        MAGIC, VERSION, params.time_cost, params.memory_kib, params.parallelism, salt, nonce
    )
    key = derive_key(password, salt, params)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, header)  # header is the AAD
    return header + ciphertext


def decrypt(blob: bytes, password: str) -> bytes:
    if len(blob) < HEADER_LEN + TAG_LEN:
        raise NotACloakFile("Data is too short")

    header = blob[:HEADER_LEN]
    magic, version, time_cost, memory_kib, parallelism, salt, nonce = _HEADER.unpack(header)

    if magic != MAGIC:
        raise NotACloakFile("Not a Cloak file")
    if version != VERSION:
        raise NotACloakFile(f"Unsupported version {version}")
    if not (1 <= time_cost <= MAX_TIME_COST
            and 1 <= parallelism <= MAX_PARALLELISM
            and 8 * parallelism <= memory_kib <= MAX_MEMORY_KIB):
        raise NotACloakFile("Invalid key-derivation settings in header")

    params = KdfParams(time_cost, memory_kib, parallelism)
    key = derive_key(password, salt, params)
    try:
        return AESGCM(key).decrypt(nonce, blob[HEADER_LEN:], header)
    except InvalidTag:
        raise WrongPasswordOrCorrupted("Wrong password, or the file was modified") from None


__all__ = [
    "CloakError", "NotACloakFile", "WrongPasswordOrCorrupted", "MAX_TIME_COST",
    "MAX_MEMORY_KIB", "MAX_PARALLELISM", "TAG_LEN", "encrypt", "decrypt",
]
